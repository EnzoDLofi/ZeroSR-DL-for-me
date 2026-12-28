"""Check a qualified worker against the earlier held item, Cycles edges and the game pilot."""
from argparse import ArgumentParser
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

from build import HERE, digest
from clips import load_build, require
from post_mode import usage
from qualification_report import verify
from qualify import PILOT, TURBINE, read
from temporal_bounds import WORLD, write


def run(folder, step, program, *args):
    print('Checking', step, flush=True)
    with (folder / (step + '.log')).open('xb') as log:
        subprocess.run([sys.executable, '-B', HERE / program, *args],
                       stdout=log, stderr=subprocess.STDOUT, check=True)


def bind(public, receipt, worker):
    verify(public, receipt)
    worker = worker or public / 'worker'
    require(load_build(worker) == read(public / 'station/report.json')['build'],
            'cross-check needs the same verified worker')
    return worker / 'zero'


def replay_world(archive, trial, output):
    # Pair only the archived world renderer with the qualified GPU worker.
    # Neither original build directory is modified or imported into the other.
    old, config = load_build(archive / 'b2'), load_build(trial.parent)
    evidence = read(WORLD)
    require(old == evidence['builds'][evidence['captures']['town-pan']['zero']] and
            all(old['bin_sha256'][k] == config['bin_sha256'][k] for k in ('metrics', 'recenter')),
            'wrong world renderer or changed metric')
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        require(shutil.disk_usage(root).free >= 3 << 30, 'insufficient world scratch space')
        adapter = root / 'adapter'
        adapter.mkdir()
        for name in config['bin_sha256']:
            if name != 'render':
                (adapter / name).symlink_to(trial.parent / name)
        (adapter / 'render').symlink_to(archive / 'b2/render')
        for key in ('source_sha256', 'bin_sha256'):
            config[key]['render'] = old[key]['render']
        (adapter / 'build.json').write_text(json.dumps(config, allow_nan=False))
        run(output, 'world', 'suite.py', adapter, archive / 'world-textures', root / 'renders',
            '--previous', WORLD)
        shutil.move(root / 'renders', output / 'world')


def match(report, name, public):
    """A coherent cross-check uses the very same outputs as the sealed public comparison."""
    config = read(public / 'checks.json')
    require(report['candidates'][name] == config['candidate']['workers']['zero'],
            'wrong profile worker')
    for scene, shot in report['shots'].items():
        if scene == 'pilot':
            sha = read(public / 'pilot/split.json')['inputs']['trial']['rgba_sha256']
        else:
            location = public / 'engine-trial' / scene / 'report.json'
            sha = read(location)['results']['zero-accum']['sha256']
        require(shot['inputs'][name] == sha, 'different profile pixels')


def discard_frames(profile, keys, suffix):
    inputs = read(profile / 'split.json')['inputs']
    for alias in keys:
        path = profile / alias / suffix
        require(path.resolve() == path and path.stat().st_nlink == 1 and
                digest(path) == inputs[alias]['rgba_sha256'], 'unexpected private stream')
        path.unlink()


def crosscheck(a):
    require(int(os.getenv('THOR_JOBS', '0')) >= 1, 'launch through host_slots.py')
    os.umask(0o077)
    trial = bind(a.public, a.receipt, a.bin)
    args = ['--binary', 'trial', trial, '--minimum']
    keys = {'trial': a.public}
    if a.peer:
        folder = Path(a.peer[0]).resolve()
        peer = bind(folder, a.peer[1], a.peer_bin)
        require(digest(trial) != digest(peer), 'same trial and peer')
        args += ['--binary', 'peer', peer]
        keys['peer'] = folder
    out = a.output
    require(not any(out.is_relative_to(p) for p in keys.values()), 'keep new results outside sealed runs')
    out.mkdir()
    votes = None
    if a.tails:
        args.append('--retain')
        votes = out / 'tails'
        votes.mkdir()
    pilot = a.public / 'pilot'
    if a.peer or a.tails:
        # A joint gradient target needs both output streams in the same fit.
        game, pilot = a.archive / 'longshot', out / 'pilot'
        witness = game / 'pilot-witness.json'
        require(digest(witness) == PILOT, 'different public pilot')
        run(out, 'pilot', 'longshot/split.py', game / 'pilot', game / 'replay-pilot', witness,
            pilot, '--all', *args)
        for alias, parent in keys.items():
            state = read(parent / 'checks.json')
            require(usage(pilot / alias / 'zero/stderr.txt', state['post_motion'], 24) ==
                    state['pilot']['enhanced'], 'different pilot mode or delivery')
        if votes:
            run(out, 'pilot-tail', 'longshot/pilot_tail.py', game, pilot, votes / 'pilot',
                *(['--field', trial] if a.field else []))
            discard_frames(pilot, keys, 'zero/out.rgba')
    cases = []
    for name in read(TURBINE)['captures']:
        result = out / name
        run(out, name, 'longshot/engine_split.py', a.archive / 'cycles-v2' / name,
            a.archive / 'turbine-base' / name, result, *args)
        for alias, parent in keys.items():
            state = read(parent / 'checks.json')
            require(usage(result / alias / 'stderr.txt', state['post_motion'], 24) ==
                    state['engine'][name]['enhanced'], 'different mode or delivery')
        if votes:
            run(out, name + '-tail', 'longshot/cycles_tail.py', a.archive, result, trial,
                votes / name, '--retained', *(['--field'] if a.field else []))
            discard_frames(result, keys, 'out.rgba')
        cases.append(result)
    suite = out / 'suite.json'
    run(out, 'suite', 'longshot/motion_suite.py', suite, pilot, *cases)
    for name, parent in keys.items():
        match(read(suite), name, parent)
    if not a.skip_world:
        replay_world(a.archive, trial, out)
    if a.peer:
        verify(keys['peer'], a.peer[1])
    write(a.archive, a.public, a.receipt, out / 'bounds', suite, None if a.skip_world else out / 'world', votes)


if __name__ == '__main__':
    parser = ArgumentParser(description=__doc__)
    for name in ('archive', 'public', 'output'):
        parser.add_argument(name, type=Path)
    parser.add_argument('--receipt', required=True)
    parser.add_argument('--bin', type=Path, help='external verified worker directory, if used in qualify.py')
    parser.add_argument('--peer', nargs=2, metavar=('OTHER_PUBLIC', 'OTHER_RECEIPT'))
    parser.add_argument('--peer-bin', type=Path)
    parser.add_argument('--tails', action='store_true', help='count joint severe residuals across all methods')
    parser.add_argument('--field', action='store_true', help='also replay the primary trial with flow readback')
    parser.add_argument('--skip-world', action='store_true', help='only the Cycles and pilot motion check')
    args = parser.parse_args()
    if args.peer_bin and not args.peer:
        parser.error('--peer-bin requires --peer')
    if args.field:
        args.tails = True
    for name, val in vars(args).items():
        if isinstance(val, Path):
            setattr(args, name, val.resolve())
    crosscheck(args)
