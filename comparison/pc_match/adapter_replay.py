#!/usr/bin/env python3
"""Replay archived reference scenes with a new host adapter and pinned provider."""
from argparse import ArgumentParser
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
from types import SimpleNamespace

from build import HERE, digest, tree
from clips import Clip, load_build, require, run_vendor, verify_image
from cycles_capture import read_case
from run import render, save, segment, timeline
from suite import CASES


def captures(root):
    """Only named, published development captures. Never walk an archive."""
    for family in ('station', 'world', 'turbine', 'scales', 'fullhd'):
        proof = json.loads((HERE / f'evidence/{family}/provenance.json').read_text())
        for name, spec in proof['captures'].items():
            control = name.startswith('pan-')
            folders = {'station': 'station-controls' if control else 'station-cache',
                       'world': 'controls' if control else 'suite', 'turbine': 'turbine-base',
                       'scales': 'scales27', 'fullhd': 'scales27/turbine'}
            cycles = 'scales27/cycles' if family == 'fullhd' else 'cycles-v2'
            yield (family + '-' + name, root / folders[family] / name,
                   root / cycles / name, spec['report_sha256'])


def restore(args, capture, schema, clip, part, path):
    files = schema['sources'][clip.pattern][part]['files']
    if args.scene == 'station' and clip.pattern == 'rgss' and (capture / 'in.rgba.zst').exists():
        require(not args.resize, 'unexpected segmented cache')
        path.mkdir()
        for name in files:
            with (path / name).open('xb') as out:
                subprocess.run(['zstd', '-q', '-d', '-c', capture / (name + '.zst')],
                               stdout=out, check=True)
    else:
        with tempfile.TemporaryDirectory(dir=path.parent) as raw:
            render(args, clip, Path(raw), False)
            segment(Path(raw), path, clip, args.frames)
    require(clip.inspect(path) == files, 'regenerated inputs differ')
    return files


def replay(a, label, capture, cycles, sha):
    report = capture / 'report.json'
    schema = json.loads(report.read_text())
    require(digest(report) == sha and schema['complete'], 'changed capture ' + label)
    vendor, suffix = a.arm.split('-', 1)
    require(vendor in ('dlss', 'fsr4') and a.arm in schema['results'], 'arm unavailable')
    prior = schema['results'][a.arm]
    settings = SimpleNamespace(**schema['settings'], bin=a.bin)
    if label.startswith('world-'):
        settings.bin = a.archive / 'b2'
        settings.textures = a.archive / 'world-textures' / ('tex' + str(CASES[capture.name][0]))
        require(tree(settings.textures, '*.rgba') == schema['textures'], 'different material')
    if settings.scene == 'turbine':
        settings.cycles = cycles
        settings.engine = read_case(settings)
    else:
        renderer = 'station' if settings.scene == 'station' else 'render'
        require(digest(settings.bin / renderer) == schema['build']['bin_sha256'][renderer],
                'different renderer')
    pattern = suffix if suffix in ('off', 'halton', 'rgss') else 'rgss'
    stages = timeline(settings, pattern)
    binary = load_build(a.bin)['bin_sha256'][vendor]
    library = digest(a.library)
    trace = []
    with tempfile.TemporaryDirectory() as scratch:
        root = Path(scratch)
        combined = root / 'all.rgba'
        for i, (clip, old) in enumerate(zip(stages, prior['segments'], strict=True)):
            require(library == old['library']['binary_sha256'], 'different provider')
            with tempfile.TemporaryDirectory(dir=root) as temp:
                path, out = Path(temp) / 'src', Path(temp) / 'provider'
                files = restore(settings, capture, schema, clip, i, path)
                item = run_vendor(a.bin, vendor, a.library, clip, path, out, old['signals'].split()[0])
                require(all(old.get(k) == item.get(k) for k in
                            ('provider', 'gpu', 'signals', 'model', 'settings', 'camera')),
                        'different provider configuration')
                require(clip.inspect(path) == files, 'changed inputs')
                image = out / 'out.rgba'
                if len(stages) == 1:
                    image.replace(combined)
                else:
                    with image.open('rb') as src, combined.open('ab') as dst:
                        shutil.copyfileobj(src, dst, 8 << 20)
                trace.append(dict(prior=old['rgba_sha256'], observed=item['rgba_sha256'],
                                  stdout=digest(out / 'stdout.txt'), mode=item.get('settings', [])))
        if settings.hud == 'post':
            staged = root / 'hud.rgba'
            subprocess.run([settings.bin / 'station', 'overlay', combined, staged,
                            *map(str, settings.display), str(settings.frames)], check=True)
            combined = staged
        output = verify_image(combined, Clip(*settings.input, *settings.display, settings.frames,
                                             settings.fps, 'off'))
    require(load_build(a.bin)['bin_sha256'][vendor] == binary and digest(a.library) == library
            and digest(report) == sha, 'changed workers or reports')
    return dict(label=label, report=sha, arm=a.arm, frames=settings.frames, prior=prior['sha256'],
                observed=output, provider=library, worker=binary, segments=trace)


if __name__ == '__main__':
    p = ArgumentParser(description=__doc__)
    for name in ('archive', 'bin', 'library', 'output'):
        p.add_argument(name, type=Path)
    p.add_argument('--arm', default='dlss-rgss')
    p.add_argument('--case', action='append')
    args = p.parse_args()
    jobs = [row for row in captures(args.archive) if not args.case or row[0] in args.case]
    require(jobs and (not args.case or len(jobs) == len(args.case)), 'unknown or duplicate case')
    os.umask(0o077)
    args.output.mkdir(mode=0o700)
    records = []
    for item in jobs:
        record = replay(args, *item)
        records.append(record)
        save(args.output / (item[0] + '-' + args.arm + '.json'), record)
        print(item[0], 'match' if record['prior'] == record['observed'] else 'different', flush=True)
    save(args.output / 'proof.json', records)
