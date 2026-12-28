#!/usr/bin/env python3
"""Produce, verify and replay original Blender Cycles captures with real engine passes."""
import hashlib
import json
import math
import os
import shutil
import subprocess
import sys
import tempfile
from argparse import ArgumentParser
from dataclasses import asdict, dataclass
from pathlib import Path

from build import HERE, digest
from clips import Clip, require
from previous import options as prior_options

PATTERNS = ('rgss', 'off', 'halton')
SOURCES = ('in.rgba', 'depth.r32f', 'motion.rg16f', 'reactive.r8', 'source.txt', 'ledger.txt')
CENTERS = ('flow.bin', 'id.bin', 'instance.u32', 'coverage.r8')
COLOR = ('truth.rgba', 'truth.rgb16f')
SCRIPT = HERE / 'turbine.py'


@dataclass(frozen=True)
class Case:
    camera: str
    seed: int
    source: tuple = (768, 432)
    output: tuple = (1152, 648)
    frames: int = 24
    fps: float = 30.0
    spp: int = 16

    def clip(self, pattern):
        if pattern == 'native':
            return Clip(*self.output, *self.output, self.frames, self.fps, 'off')
        return Clip(*self.source, *self.output, self.frames, self.fps, pattern)

    def settings(self):
        return {'camera': self.camera, 'seed': self.seed, 'input': list(self.source), 'display': list(self.output),
                    'frames': self.frames, 'fps': self.fps, 'spp': self.spp}


CASES = {
    'turbine-pan': Case('pan', 18113),
    'turbine-walk': Case('walk', 18121),
    'turbine-still': Case('rest', 18127),
}


def fresh_render(blender, folder, case, pattern, truth, log, *, program=SCRIPT):
    """One offline factory session with a private HOME and one allowed CPU."""
    clip = case.clip(pattern)
    clip.write(folder)
    native = pattern == 'native'
    side = 2 if native else math.isqrt(case.spp)
    with tempfile.TemporaryDirectory(dir=folder) as session:
        home = Path(session)
        env = {
            'PATH': os.environ['PATH'], 'HOME': session, 'TMPDIR': session,
            'XDG_CACHE_HOME': str(home / 'cache'), 'XDG_CONFIG_HOME': str(home / 'config'),
            'XDG_DATA_HOME': str(home / 'data'), 'BLENDER_USER_RESOURCES': str(home / 'resources'),
            'OPENBLAS_NUM_THREADS': '1', 'OMP_NUM_THREADS': '1', 'OIIO_THREADS': '1',
        }
        command = [
            'taskset', '-c', str(min(os.sched_getaffinity(0))), blender, '--offline-mode', '--background',
            '--factory-startup', '--disable-autoexec', '-t', '1', '--python-exit-code', '1',
            '--python', program, '--', folder.resolve(), case.camera, str(case.seed), str(int(truth)),
            str(side), str(int(native)),
        ]
        with log.open('x') as output:
            result = subprocess.run(command, cwd=home, env=env, stdout=output, stderr=subprocess.STDOUT, check=False)
        require(result.returncode == 0, 'Cycles failed, see ' + str(log))
    proof = json.loads((folder / 'engine-witness.json').read_text())
    check_engine(proof, case.frames)
    return proof


def check_engine(proof, frames):
    require(proof['engine'] == 'CYCLES' and proof['device'] == 'CPU' and proof['mesh_objects'] == 556
            and proof['frames'] == frames and proof['version'] and proof['build'], 'unexpected Cycles context')
    limits = {'lens_shift_error': .00035, 'view_depth': .0001}
    for axis in ('x', 'y'):
        limits.update({'motion_' + axis: .01, 'label_' + axis: .08,
                       'label_' + axis + '_p50': .0015, 'label_' + axis + '_p99': .01})
    for field, limit in limits.items():
        require(0 <= proof[field] <= limit, 'engine witness outside tolerance ' + field)


def freeze(destination, raw, keys):
    destination.mkdir()
    for name in keys:
        with (destination / (name + '.zst')).open('xb') as file:
            subprocess.run(['zstd', '-q', '-3', '--single-thread', '-c', raw / name], stdout=file, check=True)


def pack_case(folder, case, blender):
    from run import check_reference
    folder.mkdir(mode=0o700)
    record = {'schema': 1, 'settings': case.settings(), 'renderer_sha256': digest(SCRIPT),
                  'blender_sha256': digest(blender), 'proofs': {}, 'sources': {}}
    for pattern in (*PATTERNS, 'native'):
        print(folder.name, pattern, flush=True)
        truth = pattern in ('rgss', 'native')
        with tempfile.TemporaryDirectory(dir=folder) as temporary:
            raw = Path(temporary)
            record['proofs'][pattern] = fresh_render(
                blender, raw, case, pattern, truth, folder / (pattern + '.log'))
            if pattern != 'native':
                files = record['sources'][pattern] = case.clip(pattern).inspect(raw)
                require(set(files) == set(SOURCES), 'missing Cycles source')
                freeze(folder / pattern, raw, SOURCES)
            if truth:
                n = math.prod(case.output) * case.frames
                files = check_reference(raw, n)
                if pattern == 'native':
                    for name in CENTERS:
                        require(files[name] == record['reference'][name], 'changed display centers ' + name)
                    record['native'] = files
                    freeze(folder / 'native', raw, COLOR)
                else:
                    record['reference'] = files
                    freeze(folder / 'reference', raw, (*COLOR, *CENTERS))
    require(digest(SCRIPT) == record['renderer_sha256'] and digest(blender) == record['blender_sha256'],
            'renderer changed during capture')
    validate(record, case)
    (folder / 'index.json').write_text(json.dumps(record, indent=2, sort_keys=True, allow_nan=False) + '\n')


def check_sampler(record, case):
    sampling = record['grid']
    require(sampling['sampler'] == digest(HERE / 'subpasses.py') and sampling['driver'] == digest(HERE / 'scale_cycles.py')
            and case.spp == 16, 'different supersampling setup')
    proof = sampling['reference_proof']
    check_engine(proof, case.frames)
    require(proof['subpasses'] == 4*case.frames and proof['film'] == [2*v for v in case.output] and
            proof['film'][0]*proof['film'][1] <= 18000000 and
            all(proof[k] == record['proofs']['rgss'][k] for k in ('version', 'build')),
            'incomplete supersample grid or wrong engine')


def validate(record, case):
    require(record['schema'] == 1 and record['settings'] == case.settings(), 'wrong engine timeline')
    require(record['renderer_sha256'] == digest(SCRIPT), 'different turbine scene')
    if 'grid' in record:
        check_sampler(record, case)
    else:
        require(math.prod(case.output)*case.spp <= 18000000, 'missing bounded AA witness')
    require(set(record['sources']) == set(PATTERNS) and
            set(record['proofs']) == {'native', *PATTERNS}, 'wrong engine passes')
    for proof in record['proofs'].values():
        check_engine(proof, case.frames)
        for key in ('version', 'build'):
            require(proof[key] == record['proofs']['rgss'][key], 'mixed Cycles builds')
    for name in ('reference', 'native'):
        require(set(record[name]) == {*CENTERS, *COLOR}, 'missing engine reference')
    for name in CENTERS:
        require(record['reference'][name] == record['native'][name], 'engine center drift')
    for files in record['sources'].values():
        require(set(files) == set(SOURCES), 'incomplete engine inputs')
    for name in ('in.rgba', 'source.txt', 'ledger.txt'):
        require(len({v[name] for v in record['sources'].values()}) == len(PATTERNS),
                'camera phase had no effect on ' + name)


def read_case(args):
    path = args.cycles / 'index.json'
    record = json.loads(path.read_text())
    case = Case(args.camera, args.seed, tuple(args.input), tuple(args.display), args.frames, args.fps, args.spp)
    validate(record, case)
    return dict(record, index_sha256=digest(path))


def restore(args, clip, path, truth, native=False):
    """Materialize only this timeline. run.py separates the engine files from the Zero input."""
    record = args.engine

    def expand(group, names, hashes):
        for name in names:
            src = args.cycles / group / (name + '.zst')
            target = path / name
            with target.open('xb') as file:
                subprocess.run(['zstd', '-q', '-d', '-c', src], stdout=file, check=True)
            require(digest(target) == hashes[name], 'changed Cycles stream ' + name)

    if not native:
        files = record['sources'][clip.pattern]
        clip.write(path)
        for key in ('source.txt', 'ledger.txt'):
            require(digest(path / key) == files[key], 'different input ledger ' + key)
        expand(clip.pattern, SOURCES[:-2], files)
    if truth:
        group = 'native' if native else 'reference'
        expand(group, COLOR, record[group])
        expand('reference', CENTERS, record[group])


def validate_suite(runs):
    from station_checks import DIAGNOSTICS, VENDORS, ZERO, check_arms
    require(set(runs) == set(CASES), 'expected three complete Cycles paths')
    identity = None
    for name, case in CASES.items():
        run = runs[name]
        expected = case.settings() | {'scene': 'turbine', 'warm': 12, 'change': 12,
                                      'resize': None, 'bias': '0', 'hud': 'hidden'}
        require(run['settings'] == expected, 'wrong turbine trajectory ' + name)
        record = run['engine'].copy()
        index = record.pop('index_sha256')
        encoded = (json.dumps(record, indent=2, sort_keys=True, allow_nan=False) + '\n').encode()
        require(index == hashlib.sha256(encoded).hexdigest(), 'changed engine manifest')
        validate(record, case)
        if identity is None:
            identity = record['blender_sha256']
        require(identity == record['blender_sha256'], 'mixed engine binaries')
        require(run['reference'] == record['reference'] and
                run['results']['native']['sha256'] == record['native']['truth.rgba'], 'different truth')
        require(set(run['sources']) == set(PATTERNS), 'incomplete engine comparison')
        for pattern in PATTERNS:
            entry, = run['sources'][pattern]
            clip = json.loads(json.dumps(asdict(case.clip(pattern))))
            require(entry['clip'] == clip and entry['lod'] == 0 and
                    entry['files'] == record['sources'][pattern], 'different Cycles input ' + pattern)
        modes = set(PATTERNS)
        if case.camera != 'rest':
            modes.update(DIAGNOSTICS)
        arms = {'native', *ZERO, *(v + '-' + m for v in VENDORS for m in modes)}
        require(set(run['results']) == arms, 'wrong turbine comparison arms')
        for arm, result in run['results'].items():
            if arm == 'native':
                continue
            trace, = result['segments']
            require(trace['rgba_sha256'] == result['sha256'], 'different provider stream')
    check_arms(runs)


def schedule(args):
    require(not args.previous or not (args.dlss or args.fsr4), 'no vendor paths on a Zero rerun')
    require(args.previous or (args.dlss and args.fsr4), 'both vendor libraries required')
    require(not args.retain or args.retain in args.cases, 'retain a scheduled case')
    for name in sorted(args.cases, key=lambda x: x == args.retain):
        case = CASES[name]
        cmd = [sys.executable, '-B', HERE / 'run.py', args.bin, args.output / name,
               '--scene', 'turbine', '--cycles', args.cache / name, '--camera', case.camera,
               '--seed', str(case.seed), '--spp', str(case.spp), '--input', 'x'.join(map(str, case.source)),
               '--display', 'x'.join(map(str, case.output)), '--fps', str(case.fps), '--frames', str(case.frames),
               '--warm', str(case.frames // 2)]
        if args.recenter:
            cmd += ['--recenter']
        if args.previous:
            cmd += prior_options(args.previous, name) + ['--skip-native', '--patterns', 'rgss', 'off']
        else:
            cmd += ['--dlss', args.dlss, '--fsr4', args.fsr4]
            if case.camera != 'rest':
                cmd += ['--diagnostics']
        if getattr(args, 'phase_bin', None):
            cmd += ['--phase-bin', args.phase_bin]
        if getattr(args, 'phase_matched', False):
            cmd += ['--phase-matched']
        if getattr(args, 'pack_phase', False):
            cmd += ['--pack', 'zero-accum', 'zero-current', 'zero-center']
            if not args.previous:
                cmd += ['native', 'dlss-rgss', 'fsr4-rgss']
        if args.retain == name:
            cmd += ['--retain', 'zero-accum']
            if not args.previous:
                cmd += ['dlss-rgss', 'fsr4-rgss']
        yield name, list(map(str, cmd))


def main(args):
    require(len(set(args.cases)) == len(args.cases), 'duplicate Cycles case')
    if args.action == 'pack':
        blender = shutil.which('blender')
        require(blender, 'Blender with Cycles is required to capture this scene')
        args.cache.mkdir(mode=0o700, exist_ok=True)
        for name in args.cases:
            pack_case(args.cache / name, CASES[name], Path(blender))
        return
    commands = list(schedule(args))
    args.output.mkdir(mode=0o700)
    (args.output / 'commands.json').write_text(json.dumps(commands, indent=2) + '\n')
    for name, cmd in commands:
        print('Starting', name, flush=True)
        subprocess.run(cmd, check=True)


if __name__ == '__main__':
    parser = ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest='action', required=True)
    pack = actions.add_parser('pack', help='render and compress the engine capture on CPU')
    run = actions.add_parser('run', help='use the frozen engine capture with the ordinary PC harness')
    run.add_argument('bin', type=Path)
    for task in (pack, run):
        task.add_argument('cache', type=Path)
        task.add_argument('--cases', choices=tuple(CASES), nargs='+', default=list(CASES))
    run.add_argument('output', type=Path)
    run.add_argument('--dlss', type=Path)
    run.add_argument('--fsr4', type=Path)
    run.add_argument('--retain', choices=tuple(CASES))
    run.add_argument('--pack-phase', action='store_true', help='verify and retain phase comparison streams')
    run.add_argument('--phase-bin', type=Path, help='inline cycle diagnostic from build.py --phase')
    run.add_argument('--phase-matched', action='store_true', help='also normalize cycle contrast')
    run.add_argument('--previous', type=Path)
    run.add_argument('--recenter', action='store_true')
    main(parser.parse_args())
