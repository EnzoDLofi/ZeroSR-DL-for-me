#!/usr/bin/env python3
"""Exercise data-dependent Vulkan paths with synchronization validation enabled."""
from argparse import ArgumentParser
from dataclasses import replace
import os
from pathlib import Path
import tempfile

from build import digest
from clips import check_validation, load_build, require
from run import save
from transition_workers import FOV, check_labels, integrated, pack, zero
from transitions import labels, render
from validation import classify

JOBS = (('drs', 'rgss'), ('drs', 'off'), ('half', 'rgss'), ('fixed', 'ffx'), ('exposure', 'rgss'))


def plan(case, pattern):
    slots = [0, 1, 2, 0]*3 if case == 'drs' else [0]*(24 if case == 'exposure' else 12)
    clips = [replace(c, frames=len(slots)) for c in labels(case, pattern)]
    keys = ['zero'] if case == 'drs' else []
    return slots, clips, keys + ['dlss', 'fsr4']


def check(folder, key, case, pattern):
    out = (folder / 'stdout.txt').read_text()
    err = (folder / 'stderr.txt').read_text()
    slots, clips, _ = plan(case, pattern)
    check_validation(out.splitlines(), folder)
    if key == 'zero':
        stack = err.partition('vkCreateDevice layer callstack')[2]
        require('VK_LAYER_KHRONOS_validation' in stack and 'libVkLayer_khronos_validation.so' in stack,
                'no validation layer on compositor')
        require([int(line.split()[0]) for line in out.splitlines()] == list(range(len(slots))),
                'incomplete compositor frames')
    else:
        require(classify(out, err, len(slots))['clean'], 'synchronization validation failed')
        check_labels(out.splitlines(), clips, slots, case == 'exposure',
                     pattern == 'ffx' and key == 'fsr4', case == 'half' and key == 'dlss', FOV)
        if case == 'half' and key == 'dlss':
            require('capacity 1280 720' in out.splitlines(), 'incorrect Quality allocation')
    return {'frames': len(slots), 'stdout': digest(folder / 'stdout.txt'),
            'stderr': digest(folder / 'stderr.txt'), 'alerts': 0}


def exercise(bins, output, libraries):
    setup = load_build(bins)
    output.mkdir(mode=0o700)
    os.environ.update(VK_INSTANCE_LAYERS='VK_LAYER_KHRONOS_validation',
                      VK_LAYER_VALIDATE_SYNC='1', VK_LOADER_DEBUG='layer')
    for case, pattern in JOBS:
        slots, clips, keys = plan(case, pattern)
        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch)
            sources = []
            for c in clips:
                path = root / str(c.iw)
                path.mkdir()
                render(bins / ('station-ev' if case == 'exposure' else 'station'), path, c)
                c.inspect(path)
                sources.append((c, path))
            for key in keys:
                folder = output / f'{case}-{pattern}-{key}'
                if key == 'zero':
                    pack(sources, root / 'raw')
                    zero(bins, clips, slots, root / 'raw', folder, False)
                else:
                    integrated(bins, key, libraries[key], sources, slots, folder,
                               quality=case == 'half' and key == 'dlss', automatic=case == 'exposure')
                check(folder, key, case, pattern)
                (folder / 'out.rgba').unlink()
    require(load_build(bins) == setup, 'changed workers')
    return evidence(output, setup, libraries)


def evidence(output, setup, libraries):
    checks = {}
    for case, pattern in JOBS:
        for key in plan(case, pattern)[2]:
            name = f'{case}-{pattern}-{key}'
            checks[name] = check(output / name, key, case, pattern)
    return {'workers': {k: v for k, v in setup['bin_sha256'].items() if k.endswith('-drs')},
            'libraries': {k: digest(v) for k, v in libraries.items()}, 'checks': checks}


if __name__ == '__main__':
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('bin', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--dlss', type=Path, required=True)
    parser.add_argument('--fsr4', type=Path, required=True)
    args = parser.parse_args()
    os.umask(0o077)
    summary = exercise(args.bin, args.output, {'dlss': args.dlss, 'fsr4': args.fsr4})
    save(args.output / 'validation.json', summary)
    print('Passed', len(summary['checks']), 'transition checks')
