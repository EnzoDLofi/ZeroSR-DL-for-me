#!/usr/bin/env python3
"""Frozen camera paths and their paired controls in the independent station scene."""
from argparse import ArgumentParser
from dataclasses import dataclass, replace
import json
from pathlib import Path
import subprocess
import sys

from build import HERE
from clips import require
from previous import options as prior_options


@dataclass(frozen=True)
class Case:
    camera: str
    seed: int
    hud: str
    effect: str = 'base'
    bias: str = '0'


PRIMARY = {
    'station-still': Case('rest', 7001, 'hidden'),
    'station-pan': Case('pan', 7229, 'fixed'),
    'station-walk': Case('walk', 7351, 'blink'),
    'station-turn': Case('turn', 7411, 'shifted', 'stacked'),
    'station-brake': Case('stopgo', 7481, 'hidden', 'bare'),
    'station-cut': Case('cut', 7523, 'post', 'stacked'),
}
PAN = PRIMARY['station-pan']
CONTROLS = {
    **{'pan-' + hud: replace(PAN, hud=hud) for hud in ('hidden', 'shifted', 'blink', 'post')},
    **{'pan-' + effect: replace(PAN, effect=effect) for effect in
       ('bare', 'tram', 'wind', 'glass', 'sparks', 'grain', 'soft', 'taa')},
    **{'pan-' + policy: replace(PAN, bias=policy) for policy in ('native', 'amd')},
}
CASES = {**PRIMARY, **CONTROLS}


def schedule(args):
    require(0 <= args.wave <= 400000, 'wave outside seed range')
    require(not args.previous or not (args.dlss or args.fsr4), 'no vendor paths on a Zero rerun')
    require(args.previous or (args.dlss and args.fsr4), 'both vendor libraries required')
    names = args.cases or list(CONTROLS if args.controls else PRIMARY)
    require(len(names) == len(set(names)), 'duplicate cases')
    require(not args.retain or args.retain in names, 'retain a scheduled case')
    # Keep peak disk use bounded. Leave retained raw streams to the last case.
    for name in sorted(names, key=lambda n: n == args.retain):
        case = CASES[name]
        seed = case.seed + 10007 * args.wave
        cmd = [sys.executable, '-B', HERE / 'run.py', args.bin, args.output / name, '--scene', 'station',
               '--camera', case.camera, '--seed', str(seed), '--hud', case.hud, '--effect', case.effect,
               '--bias', case.bias, '--spp', str(args.spp),
               '--input', '1280x720', '--display', '1920x1080', '--frames', '24', '--warm', '12', '--fps', '30']
        if args.recenter:
            cmd += ['--recenter']
        if name == args.retain:
            cmd += ['--retain', 'zero-accum']
            if not args.previous:
                cmd += ['dlss-rgss', 'fsr4-rgss']
        if args.previous:
            cmd += prior_options(args.previous, name) + ['--skip-native']
        else:
            cmd += ['--dlss', args.dlss, '--fsr4', args.fsr4]
            if name in ('station-pan', 'station-turn'):
                cmd += ['--diagnostics']
        if name in CONTROLS or args.previous:
            cmd += ['--patterns', 'rgss', 'off']
        yield name, list(map(str, cmd))


def main(args):
    commands = list(schedule(args))
    args.output.mkdir(mode=0o700)
    (args.output / 'commands.json').write_text(json.dumps(commands, indent=2) + '\n')
    for name, command in commands:
        print('Starting', name, flush=True)
        subprocess.run(command, check=True)
        print('Completed', name, flush=True)


def parser():
    p = ArgumentParser(description=__doc__)
    p.add_argument('bin', type=Path)
    p.add_argument('output', type=Path)
    group = p.add_mutually_exclusive_group()
    group.add_argument('--cases', choices=tuple(CASES), nargs='+')
    group.add_argument('--controls', action='store_true', help='run the paired pan controls')
    p.add_argument('--wave', type=int, default=0, help='predeclare a fresh set before fixing upscalers')
    p.add_argument('--spp', type=int, default=256)
    p.add_argument('--dlss', type=Path)
    p.add_argument('--fsr4', type=Path)
    p.add_argument('--retain', choices=tuple(CASES), help='keep raw output streams for blind review')
    p.add_argument('--recenter', action='store_true', help='request recenter=1 on Zero temporal')
    p.add_argument('--previous', type=Path, help='paired Zero rerun against a suite directory or provenance.json')
    return p


if __name__ == '__main__':
    main(parser().parse_args())
