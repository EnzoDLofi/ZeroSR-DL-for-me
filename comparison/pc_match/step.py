#!/usr/bin/env python3
"""Replay one moving resolution change, with fresh histories and frame-level controls."""
from argparse import ArgumentParser
import csv
import json
from pathlib import Path
import subprocess
import sys

from build import HERE, digest
from clips import require
from run import save

BASELINE = 'step-baseline.json'


def export(run):
    data = json.loads((run / 'report.json').read_text())
    require(data['complete'], 'incomplete run')
    reference = {k: data[k] for k in ('schema', 'complete', 'settings', 'textures', 'reference', 'sources')}
    reference['results'] = {k: v['sha256'] for k, v in data['results'].items()}
    reference['build'] = data['build']
    save(run / BASELINE, reference)
    zero = data['results']['zero-accum']
    controls = [n for n in ('zero-current', 'zero-center', 'dlss-rgss', 'fsr4-rgss',
                             'dlss-halton', 'fsr4-halton') if n in data['results']]
    offset = 0
    with (run / 'step.csv').open('x', newline='') as file:
        out = csv.writer(file, lineterminator='\n')
        out.writerow(['frame', 'width', 'height', 'reset', 'locked', 'verdict', 'accum_mae',
                      'accum_severe', 'accum_flicker', *[k + '_mae' for k in controls]])
        for entry, part in zip(data['sources']['rgss'], zero['segments'], strict=True):
            clip = entry['clip']
            count = 0
            for i, locked in enumerate(part['locked_total']):
                f = offset + i
                frame = zero['per_frame'][f]
                require(locked - count in (0, 1), 'invalid lock counter')
                values = [data['results'][name]['per_frame'][f]['mae'] for name in controls]
                out.writerow([f, clip['iw'], clip['ih'], int(i == 0), locked - count, part['verdict'][i],
                              f"{frame['mae']:.6f}", frame['severe'],
                              '' if frame['flicker'] is None else f"{frame['flicker']:.6f}",
                              *[f'{v:.6f}' for v in values]])
                count = locked
            offset += clip['frames']
    require(offset == data['settings']['frames'], 'incomplete segments')


def main(args):
    command = [sys.executable, '-B', HERE / 'run.py', args.bin, args.output,
               '--textures', args.textures, '--scene', 'town', '--camera', 'pan', '--hud', args.hud,
               '--input', '640x360', '--display', '1280x720', '--resize', '857x483',
               '--change', '8', '--frames', '20', '--spp', '9', '--warm', '8', '--seed', '6133']
    if args.previous:
        command += ['--previous', args.previous, '--skip-native', '--patterns', 'rgss', 'off']
    else:
        require(args.fsr4 and args.dlss, 'supply both libraries for the original baseline')
        command += ['--dlss', args.dlss, '--fsr4', args.fsr4, '--repeat-truth']
    if args.recenter:
        command += ['--recenter']
    subprocess.run(command, check=True)
    export(args.output)
    if args.previous:
        old = json.loads(args.previous.read_text())['results']
        new = json.loads((args.output / BASELINE).read_text())['results']
        for name in ('zero-current', 'zero-center', 'zero-accum'):
            print(name, 'identical' if old[name] == new[name] else 'changed')
    print('step.csv', digest(args.output / 'step.csv'))


if __name__ == '__main__':
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('bin', type=Path)
    parser.add_argument('textures', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--dlss', type=Path)
    parser.add_argument('--fsr4', type=Path)
    parser.add_argument('--previous', type=Path, help='earlier step-baseline.json')
    parser.add_argument('--hud', choices=('hidden', 'fixed', 'shifted', 'blink'), default='shifted')
    parser.add_argument('--recenter', action='store_true', help='only an explicitly supporting Zero build')
    main(parser.parse_args())
