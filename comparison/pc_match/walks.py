"""Run one matched walk at every input size, with no vendor paths needed for a candidate."""
import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

from build import HERE, digest
from clips import load_build, require
from motion_bins import ARMS, check_controller
from phase import verify_phase_build
from scales import SIZES, check_walk, dimensions, settings


def schedule(a):
    replay = bool(a.previous)
    require(replay == bool(a.proof), 'paired work requires both source folder and receipt')
    require(not replay or not (a.dlss or a.fsr4 or a.retain), 'candidate runs only need a controller')
    require(replay or (a.dlss and a.fsr4), 'a new comparison needs both vendors')
    scene = 'turbine' if a.cycles else 'station'
    for size in SIZES[:3] if a.cycles else SIZES:
        setup = settings(scene, size)
        label = dimensions(size)
        command = [sys.executable, '-B', HERE / 'run.py', a.bin, a.output / label, '--scene', scene,
                   '--input', label, '--display', dimensions(setup['display']), '--phase-bin', a.phase,
                   '--phase-matched']
        for key in ('camera', 'seed', 'frames', 'warm', 'fps', 'spp', 'hud', 'bias'):
            command.extend(['--' + key, setup[key]])
        if a.cycles:
            command.extend(['--cycles', a.cycles / label])
        else:
            command.extend(['--effect', setup['effect']])
        if replay:
            command.extend(['--previous', a.previous / label / 'report.json', '--skip-native',
                            '--patterns', 'rgss', '--pack', 'zero-accum'])
        else:
            command.extend(['--dlss', a.dlss, '--fsr4', a.fsr4])
            if a.retain:
                command.extend(['--retain', 'zero-accum', 'dlss-rgss', 'fsr4-rgss', '--pack', 'zero-center'])
            else:
                command.extend(['--pack', *ARMS])
        yield label, list(map(str, command))


def run(a):
    require(int(os.getenv('THOR_JOBS', '0')) >= 1, 'run under host_slots.py')
    commands = dict(schedule(a))
    require(not a.only or (a.previous and a.only in commands), 'subset requires a paired size')
    scene = 'turbine' if a.cycles else 'station'
    build = load_build(a.bin)
    phase = verify_phase_build(a.phase)['bin_sha256']['phase']
    prior = {}
    if a.previous:
        proof = json.loads(a.proof.read_text())
        require(proof['phase'] == phase and proof['build']['metrics'] == build['bin_sha256']['metrics'],
                'use the same scorers')
        for name in commands:
            path = a.previous / name / 'report.json'
            require(proof['captures'][name]['report_sha256'] == digest(path), 'wrong prior comparison')
            prior[name] = json.loads(path.read_text())
        check_walk(prior, scene)
    a.output.mkdir(mode=0o700)
    results = {}
    for name, command in commands.items():
        if a.only and name != a.only:
            continue
        print('Starting', scene, name, flush=True)
        subprocess.run(command, check=True)
        record = results[name] = json.loads((a.output / name / 'report.json').read_text())
        require(record['build'] == build and record['results']['zero-accum']['phase_sha256'] == phase,
                'changed executable')
        if a.previous:
            check_controller(prior[name], record, proof['captures'][name]['report_sha256'])
            if a.identical:
                require(record['results']['zero-accum']['sha256'] == prior[name]['results']['zero-accum']['sha256'],
                        'baseline drift')
    if not a.previous:
        check_walk(results, scene)
    print('PASS paired walk' if a.previous else 'PASS new walk', scene, len(results))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ('bin', 'phase', 'output'):
        parser.add_argument(key, type=Path)
    parser.add_argument('--cycles', type=Path, help='full-HD Cycles archive, otherwise use the station')
    parser.add_argument('--previous', type=Path)
    parser.add_argument('--proof', type=Path, help='provenance.json from scales.py')
    parser.add_argument('--only', metavar='WIDTHxHEIGHT', help='diagnose one source size in a paired run')
    parser.add_argument('--identical', action='store_true', help='check the original controller replay')
    parser.add_argument('--dlss', type=Path)
    parser.add_argument('--fsr4', type=Path)
    parser.add_argument('--retain', action='store_true', help='save raw streams for repeat.py instead of packing')
    args = parser.parse_args()
    require(not args.identical or args.previous, 'identity check needs paired work')
    os.umask(0o077)
    run(args)
