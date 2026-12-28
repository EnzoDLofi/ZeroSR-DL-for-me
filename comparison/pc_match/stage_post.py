#!/usr/bin/env python3
"""Rebuild a measured post-only trial in a new local Neuron+ checkout.

Stage the experiment as a source variant. Preserve the original export, every
ordinary module and the runtime switch. This tool never installs anything.
"""
import argparse
import hashlib
import json
from pathlib import Path
import re
import struct
import subprocess
import tempfile

from build import digest
from clips import require
from rebuild_post import DISABLED, ENABLED, check, normalize, reconstruct
from repeat_delta import study
from trial_delta import load

HERE = Path(__file__).resolve().parent
DD = Path('integration/droiddeck-dev')
COMP = Path('zerosr/compositor')
TRIAL = 'post_motion_trial'


def read_index(folder, expected):
    require(digest(folder / 'index.json') == expected, 'wrong comparison receipt')
    record = load(folder)[0]
    study(HERE / 'evidence/rw2', folder)
    require(digest(folder / 'index.json') == expected, 'comparison changed')
    return record


def validate_export(target):
    require(target.resolve(strict=True) == target and not (target / 'EXPORT.json').is_symlink(),
            'redirected export')
    data = json.loads((target / 'EXPORT.json').read_bytes())
    for name, pin in data['files'].items():
        path = target / name
        require(not Path(name).is_absolute() and str(Path(name)) == name and '..' not in Path(name).parts
                and path.resolve(strict=True) == path and path.is_file(), 'unexpected export path')
        require(pin == digest(path), 'changed export '+name)
    return data


def decode(text, shader, pin=None):
    data = b''.join(struct.pack('<I', int(v, 16)) for v in re.findall(r'0x([a-f0-9]{8})u,', text))
    require(data.startswith(b'\x03\x02\x23\x07') and check.header(shader, data) == text,
            'noncanonical shader '+shader)
    if pin is not None:
        require(hashlib.sha256(data).hexdigest() == pin, 'shader mismatch '+shader)
    return data


def module(target, shader, pin=None):
    path = target / (shader.replace('.', '_')+'.h')
    return decode(path.read_bytes().decode('ascii'), shader, pin)


def plan(export, target, baseline, candidate, record):
    """Compare the entire shader family, including transitive GLSL inputs."""
    require(TRIAL not in export, 'trial already staged')
    spec = normalize(record['override'])
    sources = {p.name for p in baseline.iterdir()
               if p.suffix in ('.glsl', '.comp', '.frag', '.vert') or
               p.name.endswith(('_comp.h', '_frag.h', '_vert.h'))}
    require(sources and spec['inputs'].keys() <= sources, 'missing shader source')
    for name in sorted(sources):
        rel = str(COMP / name)
        require(export['files'].get(rel) == digest(baseline / name) == digest(target / COMP / name),
                'shader baseline changed '+name)
        want = spec['inputs'].get(name, export['files'][rel])
        require(digest(candidate / name) == want, 'unexpected module change '+name)
    for shader in ENABLED:
        module(candidate, shader, spec['shader'].get(shader))
    for shader in DISABLED:
        module(candidate, shader, spec['ordinary_spirv'].get(shader))
    return {str(COMP / name): h for name, h in spec['inputs'].items()}


def materialize(target, revision, index_pin, baseline, candidate, record):
    export = validate_export(target)
    paths = plan(export, target, baseline, candidate, record)
    selected = {
        'integration': revision,
        'inventory': digest(target / 'EXPORT.json'),
        'comparison': index_pin,
        'worker': record['fixed'],
        'patch': record['override']['patch'],
        'old': {k: export['files'][k] for k in paths},
        'files': paths,
    }
    for name in paths:
        (target / name).write_bytes((candidate / Path(name).name).read_bytes())
    export['files'].update(paths)
    export[TRIAL] = selected
    (target / 'EXPORT.json').write_text(json.dumps(export, indent=2, ensure_ascii=False)+'\n')
    require(validate_export(target) == export, 'incomplete export')
    return selected


def git(where, *args):
    return subprocess.check_output(['git', '--no-lazy-fetch', '--no-replace-objects', '-C',
                                    where, *args], text=True).strip()


def stage(source, revision, folder, pin, tools, output):
    record = read_index(folder, pin)
    source = source.resolve(strict=True)
    require(not output.exists() and not output.is_symlink(), 'choose a fresh destination')
    output = output.resolve()
    require(not output.is_relative_to(source), 'stage outside the source tree')
    require(re.fullmatch('[a-f0-9]{40}', revision) and
            git(source, 'rev-parse', revision+'^{commit}') == revision, 'need a local commit')
    with tempfile.TemporaryDirectory(dir=output.parent) as work:
        base = Path(work)
        dest = base / 'checkout'
        # Neuron+ also builds a historical baseline by commit. Keep the
        # required objects local and independent of the source checkout.
        git(source, 'clone', '--quiet', '--local', '--no-hardlinks', '--no-checkout', source, dest)
        git(dest, '-c', 'core.autocrlf=false', 'checkout', '--quiet', '--detach', revision)
        git(dest, 'remote', 'remove', 'origin')
        require(git(dest, 'rev-parse', 'HEAD') == revision and
                not git(dest, 'status', '--porcelain'), 'unclean stage')
        reconstruct(record, tools, base / 'control', control=True)
        reconstruct(record, tools, base / 'trial')
        selected = materialize(dest / DD, revision, pin, base / 'control/compositor',
                               base / 'trial/compositor', record)
        expected = {str(DD / name) for name in (*selected['files'], 'EXPORT.json')}
        require(set(git(dest, 'diff', '--name-only', 'HEAD').splitlines()) == expected,
                'unexpected changes in stage')
        git(dest, 'cat-file', '-e', validate_export(dest / DD)['private_repo_main']+'^{commit}')
        require(not output.exists() and not output.is_symlink(), 'destination appeared')
        dest.rename(output)
    return selected


def original_file(root, revision, path):
    return subprocess.check_output(['git', '--no-lazy-fetch', '--no-replace-objects',
                                    '-C', root, 'show', revision+':'+str(DD / path)])


def check_stage(root, record, pin):
    """Bind the checkout to the original inventory and exactly one source delta."""
    export = validate_export(root / DD)
    selected = export[TRIAL]
    revision = selected['integration']
    require(re.fullmatch('[a-f0-9]{40}', revision), 'unexpected revision')
    head = git(root, 'rev-parse', 'HEAD')
    require(head == revision or git(root, 'log', '-1', '--format=%P') == revision,
            'wrong integration revision')
    raw = original_file(root, revision, 'EXPORT.json')
    original = json.loads(raw)
    require(TRIAL not in original, 'recursive staging')
    spec = normalize(record['override'])
    allowed = {str(COMP / k): v for k, v in spec['inputs'].items()}
    original[TRIAL] = {
        'integration': revision,
        'inventory': hashlib.sha256(raw).hexdigest(),
        'comparison': pin,
        'worker': record['fixed'],
        'patch': spec['patch'],
        'old': {k: original['files'][k] for k in allowed},
        'files': allowed,
    }
    original['files'].update(allowed)
    require(export == original, 'wrong source variant')
    expected = {str(DD / name) for name in (*allowed, 'EXPORT.json')}
    require(set(git(root, 'diff', '--name-only', revision).splitlines()) == expected and
            not git(root, 'ls-files', '--others', '--exclude-standard'), 'unexpected tree changes')
    return revision, spec


def verify(root, folder, pin, library):
    root = root.resolve(strict=True)
    revision, spec = check_stage(root, read_index(folder, pin), pin)
    contents = library.read_bytes()
    require(contents[:6] == b'\x7fELF\x02\x01' and contents[18:20] == b'\xb7\x00',
            'expected 64-bit Android arm64 library')
    results = {}
    for shader in {**ENABLED, **DISABLED}:
        pins = spec['shader'] if shader in ENABLED else spec['ordinary_spirv']
        data = module(root / DD / COMP, shader, pins.get(shader))
        require(contents.count(data) == 1, 'missing or duplicate program '+shader)
        if shader in spec['shader']:
            header = COMP / (shader.replace('.', '_')+'.h')
            old = decode(original_file(root, revision, header).decode('ascii'), shader)
            require(old != data and old not in contents, 'stale program '+shader)
        results[shader] = hashlib.sha256(data).hexdigest()
    return {'library': hashlib.sha256(contents).hexdigest(), 'comparison': pin, 'programs': results}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='action', required=True)
    for action in ['stage', 'verify']:
        cmd = commands.add_parser(action)
        cmd.add_argument('folder', type=Path, help='public evidence folder, including index.json')
        cmd.add_argument('pin', help='SHA-256 of index.json')
        cmd.add_argument('repo', type=Path, help='local Neuron+ checkout')
        if action == 'stage':
            cmd.add_argument('revision', help='full commit for the app integration')
            cmd.add_argument('tools', type=Path, help='pinned glslc and spirv-val directory')
            cmd.add_argument('output', type=Path)
        else:
            cmd.add_argument('library', type=Path, help='extracted libdroiddeckwayland.so')
    args = parser.parse_args()
    if args.action == 'stage':
        result = stage(args.repo, args.revision, args.folder, args.pin, args.tools, args.output)
    else:
        result = verify(args.repo, args.folder, args.pin, args.library)
    print(json.dumps(result, indent=2))
