#!/usr/bin/env python3
"""Predeclared 3D comparisons. Each case is an independent run.py invocation."""
from argparse import ArgumentParser
import json
from pathlib import Path
import subprocess
import sys

from build import HERE
from previous import options as prior_options

# Independent unit is the camera path. A different bias or architecture
# on the same path remains a paired observation on that one unit.
PATHS = [
    ('forest', 'walk', 6133, 'hidden'),
    ('town', 'pan', 6263, 'fixed'),
    ('forest', 'turn', 6353, 'shifted'),
    ('mix', 'strafe', 6379, 'blink'),
    ('scrub', 'stopgo', 6389, 'hidden'),
    ('town', 'cut', 6421, 'fixed'),
]
CASES = {f'{scene}-{camera}': (i, []) for i, (scene, camera, _, _) in enumerate(PATHS)}
CASES.update({
    'pan-540': (1, ['--input', '960x540']),
    'pan-odd': (1, ['--input', '1201x675']),
    'pan-near': (1, ['--input', '1856x1044']),
    'pan-switch': (1, ['--input', '960x540', '--resize', '1280x720', '--frames', '32',
                       '--change', '12']),
    'pan-native-lod': (1, ['--bias', 'native']),
    'pan-amd-lod': (1, ['--bias', 'amd']),
    'pan-hidden': (1, ['--hud', 'hidden']),
    'pan-shifted': (1, ['--hud', 'shifted']),
    'pan-blink': (1, ['--hud', 'blink']),
})


def main(args):
    args.output.mkdir(mode=0o700)
    schedule = []
    for name in args.cases:
        i, options = CASES[name]
        scene, camera, seed, hud = PATHS[i]
        params = ['--scene', scene, '--camera', camera, '--seed', str(seed),
                  '--hud', hud, '--spp', str(args.spp), *options]
        if name in ('town-pan', 'forest-walk') and not args.previous:
            params += ['--diagnostics']
        if name == args.retain:
            params += ['--retain', 'zero-accum', 'dlss-rgss', 'fsr4-rgss', 'truth']
        if args.recenter:
            params += ['--recenter']
        if args.previous:
            params += prior_options(args.previous, name) + ['--skip-native', '--patterns', 'rgss', 'off']
        else:
            if not args.dlss or not args.fsr4:
                raise ValueError('both vendor libraries required for this suite')
            params += ['--dlss', args.dlss, '--fsr4', args.fsr4]
        command = [sys.executable, '-B', HERE / 'run.py', args.bin, args.output / name,
                   '--textures', args.textures / ('tex' + str(i)), *params]
        schedule.append((name, list(map(str, command))))
    (args.output / 'commands.json').write_text(json.dumps(schedule, indent=2) + '\n')
    for name, command in schedule:
        print('Starting', name, flush=True)
        subprocess.run(command, check=True)
        print('Completed', name, flush=True)


if __name__ == '__main__':
    p = ArgumentParser(description=__doc__)
    p.add_argument('bin', type=Path)
    p.add_argument('textures', type=Path, help='parent directory of tex0 to tex5')
    p.add_argument('output', type=Path)
    p.add_argument('--cases', choices=tuple(CASES), nargs='+', default=list(CASES)[:6])
    p.add_argument('--spp', type=int, default=16)
    p.add_argument('--dlss', type=Path)
    p.add_argument('--fsr4', type=Path)
    p.add_argument('--retain', choices=tuple(CASES), help='keep raw comparison streams for one case')
    p.add_argument('--recenter', action='store_true', help='enable the candidate only on Zero temporal')
    p.add_argument('--previous', type=Path, help='repeat the Zero arms against a suite directory or provenance.json')
    main(p.parse_args())
