#!/usr/bin/env python3
"""Build only the requested local replay adapters. No asset fetch or install."""
from argparse import ArgumentParser
import hashlib
import json
import os
import shutil
from pathlib import Path
import subprocess

HERE = Path(__file__).resolve().parent
SR = Path(os.environ.get('ZERO_RUNTIME', HERE.parents[2] / 'zerofg-neuron-plus' /
                         'integration/droiddeck-dev/zerosr')).expanduser().resolve()


def digest(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def tree(folder, pattern='*'):
    """Path-sensitive identity independent of checkout location and mtime."""
    h = hashlib.sha256()
    for p in sorted(folder.rglob(pattern)):
        if p.is_file():
            h.update(p.relative_to(folder).as_posix().encode() + b'\0')
            h.update(bytes.fromhex(digest(p)))
    return h.hexdigest()


def build(args):
    cxx = os.getenv('CXX', 'c++')
    options = ['-std=c++17', '-Wall', '-Wextra', '-Wno-missing-field-initializers', '-O2']
    out = args.output.resolve()
    out.mkdir(parents=True, mode=0o700)
    env = dict(os.environ, TMPDIR=str(out))

    def compile_one(name, inputs, *flags):
        subprocess.run([cxx, *options, *inputs, '-o', out / name, *flags], check=True, env=env)

    dependencies = {}
    sdk = {}
    for name, root in (('dlss', args.ngx), ('fsr4', args.ffx)):
        if not root:
            continue
        if name == 'dlss':
            include, library = root / 'include', root / 'lib/libnvsdk_ngx.a'
            sdk['ngx_archive'] = digest(library)
            link = [library]
        else:
            include, link = root, []
        sdk[name + '_headers'] = tree(include, '*.h')
        compile_one(name, ['-DZERO_' + name.upper(), '-isystem', include, HERE / 'replay.cpp'],
                    *link, '-lvulkan', '-ldl', '-pthread')
        adapter = 'dlss.h' if name == 'dlss' else 'fsr4_vk.h'
        dependencies[name] = {n: digest(HERE / n) for n in ('replay.cpp', adapter)}
        if args.transitions:
            compile_one(name + '-drs', ['-DZERO_' + name.upper(), '-DZERO_VARIABLE',
                                        '-isystem', include, HERE / 'replay.cpp'],
                        *link, '-lvulkan', '-ldl', '-pthread')
            dependencies[name + '-drs'] = {
                **dependencies[name], 'transitions.h': digest(HERE / 'transitions.h')}
    if args.chain:
        sr = (args.sr_source or SR).resolve(strict=True)
        bench = sr / 'temporal_bench'

        def inputs():
            sdk_files = {d: tree(args.chain / d) for d in
                         ('waylandcomp/src', 'waylandcomp/generated', 'shaders')}
            common = {n: digest(bench / n) for n in ('chain_replay.c', 'build_chain.sh')}
            common['compositor'] = tree(sr / 'compositor', '*.h')
            common['wire'] = digest(sr / 'npu_sr/zsr_npu_proto.h')
            ledger = sr / 'layer/jitter_shm.h'
            if ledger.is_file():
                common['ledger'] = digest(ledger)
            elif (sr / 'compositor/jitter_sequence.h').is_file() and (
                    'JITTER_IMAGE_LIMIT' in (sr / 'compositor/jitter_sequence.h').read_text()):
                raise RuntimeError('include layer/jitter_shm.h from the selected ZeroSR revision')
            records = {'zero': common}
            if args.transitions:
                records['zero-drs'] = {**common, 'live_replay.h': digest(bench / 'live_replay.h')}
            return sdk_files, records

        source = inputs()
        sdk['droiddeck'], workers = source
        for worker in workers:
            live = '1' if worker == 'zero-drs' else '0'
            subprocess.run(['sh', bench / 'build_chain.sh', args.chain.resolve(), out / worker],
                           check=True, env=dict(env, LIVE_REPLAY=live, REPLAY_DRIVER='0'))
        if source != inputs():
            raise RuntimeError('compositor or staging tree changed during build')
        dependencies.update(workers)
    if args.zero:
        source = args.zero.resolve(strict=True)
        identity = digest(source)
        if not os.access(source, os.X_OK):
            raise ValueError('expected an executable chain_replay')
        output = out / 'zero'
        shutil.copyfile(source, output)
        output.chmod(0o700)
        if digest(output) != identity:
            raise ValueError('chain_replay changed while copying')
        dependencies['zero'] = {}
    if args.render:
        compile_one('render', [args.render], '-lGL', '-lEGL')
        dependencies['render'] = {'render.cpp': digest(args.render)}
    if args.station or args.oracle:
        shared = ('station_gl.h', 'station_scene.inc')
        compile_one('station', [HERE / 'station.cpp'], '-lGL', '-lEGL')
        dependencies['station'] = {n: digest(HERE / n) for n in ('station.cpp', *shared)}
        if args.transitions:
            compile_one('station-ev', ['-DZERO_EV_STEP', HERE / 'station.cpp'], '-lGL', '-lEGL')
            dependencies['station-ev'] = dependencies['station']
        if args.oracle:
            compile_one('oracle', [HERE / 'oracle.cpp'], '-lGL', '-lEGL')
            dependencies['oracle'] = {n: digest(HERE / n) for n in
                                      ('oracle.cpp', 'station_oracle.inc', *shared)}
    if args.phase:
        compile_one('phase', [HERE / 'phase.cpp'], '-O3')
        dependencies['phase'] = {'phase.cpp': digest(HERE / 'phase.cpp')}
    for name in ('metrics', 'recenter'):
        src = HERE / (name + '.cpp')
        compile_one(name, [src], '-O3')
        dependencies[name] = {src.name: digest(src)}
    data = {
        'schema': 1, 'compiler': subprocess.check_output([cxx, '--version'], text=True).splitlines()[0],
        'build_script': digest(HERE / 'build.py'), 'sdk_sha256': sdk,
        'source_sha256': dependencies, 'bin_sha256': {k: digest(out / k) for k in dependencies},
    }
    if args.zero:
        data['external_chain_replay_sha256'] = identity
    if args.chain:
        hook = (sr / 'compositor/jitter_sr_hook.h').read_text()
        data['zero_options'] = ['recenter'] if '"recenter"' in hook else []
    (out / 'build.json').write_text(json.dumps(data, indent=2, sort_keys=True) + '\n')


if __name__ == '__main__':
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('output', type=Path, help='new private bin directory')
    parser.add_argument('--ngx', type=Path, help='local NGX SDK with include and lib')
    parser.add_argument('--ffx', type=Path, help='FidelityFX 2.4 root with api and upscalers')
    chain = parser.add_mutually_exclusive_group()
    chain.add_argument('--chain', type=Path, help='patched DroidDeck app/src/main/cpp')
    parser.add_argument('--sr-source', type=Path,
                        help='trusted ZeroSR tree for --chain, including temporal_bench/build_chain.sh')
    chain.add_argument('--zero', type=Path, help='local frozen chain_replay executable for paired tests')
    parser.add_argument('--render', type=Path, help='temporal_bench/render.cpp with inputs=1')
    parser.add_argument('--station', action='store_true', help='include the independent station renderer')
    parser.add_argument('--oracle', action='store_true', help='build separate station geometry diagnostics')
    parser.add_argument('--phase', action='store_true', help='build the separate cycle error diagnostic')
    parser.add_argument('--transitions', action='store_true',
                        help='also build variable-size workers and the station brightness control')
    arguments = parser.parse_args()
    if arguments.sr_source and not arguments.chain:
        parser.error('--sr-source needs --chain')
    build(arguments)
