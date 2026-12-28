"""Replay the independently qualified spatial controls with the world renderer."""

from argparse import ArgumentParser
import json
import os
from pathlib import Path

from build import digest
from clips import load_build, require
from crosscheck import replay_world
from qualify import GRADIENT, GRADIENT_PIN, PRECISION, PRECISION_PIN, read, spatial_controls
from temporal_bounds import PRIMARY, WORLD, world_record


def capture(root, pin, path):
    spatial_controls(pin)
    control = read(path)
    archive = read(WORLD)
    cases = {}
    for name in PRIMARY:
        prior = archive['captures'][name]
        current = world_record(root / name, prior, control['worker'], False)
        build = current['build']
        old = archive['builds'][prior['zero']]
        require(build['source_sha256']['zero']['compositor'] == control['compositor'] and
                all(build['bin_sha256'][k] == old['bin_sha256'][k]
                    for k in ('render', 'metrics', 'recenter')), 'different spatial worker or renderer')
        cases[name] = {k: current['results'][k]['sha256'] for k in ('zero-center', 'zero-current')}
    return {'captures': cases, 'worker': control['worker']}


def main():
    p = ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest='command', required=True)
    run = sub.add_parser('run')
    run.add_argument('archive', type=Path)
    run.add_argument('worker', type=Path)
    run.add_argument('root', type=Path)
    seal = sub.add_parser('seal')
    seal.add_argument('gradient', type=Path)
    seal.add_argument('precision', type=Path)
    seal.add_argument('output', type=Path)
    a = p.parse_args()
    os.umask(0o077)
    if a.command == 'run':
        require(int(os.getenv('THOR_JOBS', '0')) >= 1, 'use host_slots.py')
        worker = load_build(a.worker)
        require(worker['bin_sha256']['zero'] in [read(p)['worker'] for p in (GRADIENT, PRECISION)],
                'use a qualified spatial worker')
        os.environ['ZERO_POST_MOTION'] = '0'
        a.root.mkdir()
        replay_world(a.archive, a.worker / 'zero', a.root)
    else:
        item = {'world': digest(WORLD), 'controls': {
            GRADIENT_PIN: capture(a.gradient / 'world', GRADIENT_PIN, GRADIENT),
            PRECISION_PIN: capture(a.precision / 'world', PRECISION_PIN, PRECISION)}}
        with a.output.open('x') as out:
            json.dump(item, out, sort_keys=True, indent=2, allow_nan=False)
            out.write('\n')
        print(digest(a.output))


if __name__ == '__main__':
    main()
