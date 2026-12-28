"""Compare matched, private engine captures. No loader, game or originals are mounted."""
import argparse
import csv
import json
import math
import os
import resource
import shutil
import subprocess
import sys
from pathlib import Path

from instrument import HERE, digest, require
from isolated import DIAGNOSTIC, PIN, RUNTIME, local, namespace, plain

sys.path.insert(0, str(HERE.parent))
from clips import Clip, load_build, run_vendor, run_zero, verify_image

GROUPS = ('all', 'still', 'moving')


def command(folder, args):
    # Per-process mount allowlist. The Zero process cannot see the motion or
    # depth streams, the integrated output, camera or any other reconstruction.
    worker = plain(args[0])
    mounts = [(worker, '/worker')]
    spec = namespace(True)
    env = {'PATH': '/usr/bin', 'HOME': '/private', 'TMPDIR': '/tmp', 'XDG_RUNTIME_DIR': '/private/runtime',
           'XDG_CONFIG_HOME': '/private/config', 'XDG_CACHE_HOME': '/private/cache',
           'XDG_DATA_HOME': '/private/data', 'VK_DRIVER_FILES': '/usr/share/vulkan/icd.d/nvidia_icd.json',
           'OMP_NUM_THREADS': '1', 'CUDA_CACHE_DISABLE': '1'}
    for name, value in env.items():
        spec += ['--setenv', name, value]
    if worker.name in ('dlss', 'fsr4'):
        _, source, target, runtime, signals = args
        require(target == 'out.rgba' and signals == 'all', 'wrong vendor run')
        for name in ('source.txt', 'in.rgba', 'motion.rg16f', 'depth.r32f'):
            mounts.append((plain(source / name), '/input/' + name))
        binary = '/vendor/' + runtime.name
        mounts.append((plain(runtime), binary))
        params = ['/input', 'out.rgba', binary, signals]
    else:
        _, source, labels, target, *options = args
        require(source.name == 'in.rgba' and labels.name == 'ledger.txt' and target == 'out.rgba',
                'wrong compositor inputs')
        mounts += [(plain(source), '/input/in.rgba'), (plain(labels), '/input/ledger.txt')]
        params = ['/input/in.rgba', '/input/ledger.txt', 'out.rgba', *options]
    for path, destination in mounts:
        spec += ['--ro-bind', path, destination]
    spec += ['--bind', folder.resolve(), '/out', '--chdir', '/out']
    return ['/usr/bin/bwrap', *spec, '--', '/worker', *params]


def isolated(folder, args):
    folder.mkdir(mode=0o700)
    cmd = command(folder, args)
    with (folder / 'stdout.txt').open('xb') as out, (folder / 'stderr.txt').open('xb') as err:
        proc = subprocess.run(cmd, cwd=folder, check=False, env={'PATH': '/usr/bin'}, stdout=out,
                              stderr=err, stdin=subprocess.DEVNULL, timeout=120)
    require(proc.returncode == 0, f'{folder.name} failed, see private stderr.txt')
    return (folder / 'stdout.txt').read_text().splitlines()


def source_info(source):
    take = json.loads(plain(source / 'take.json').read_text())
    require(take['schema'] == 1 and take['truth'] is None and take['original_unchanged'] and
            take['diagnostic'] == DIAGNOSTIC and take['runtime'] == PIN[RUNTIME] and
            take['replay_space'] == 'sRGB 8-bit' and take['camera'] == 'reversed finite',
            'unrecognized source')
    rows = take['measured']
    require(2 <= len(rows) <= 32 and take['requested'] in ('rgss', 'off', 'native'), 'bad interval')
    row = rows[0]
    clip = Clip(row['w'], row['h'], row['ow'], row['oh'], len(rows), take['nominal_fps'],
                'halton' if take['requested'] == 'native' else take['requested'])
    expected = clip.inspect(source)
    expected['current.txt'] = digest(plain(source / 'current.txt'))
    expected['active.rgba'] = verify_image(plain(source / 'active.rgba'), clip)
    require(expected == take['input'] and 'reactive.r8' not in expected, 'source changed')
    return take, clip


def summary(path, names, clip):
    with path.open() as f:
        rows = list(csv.DictReader(f))
    want = {(a, t, g) for a in range(len(names)) for t in range(1, clip.frames) for g in GROUPS}
    observed = {}
    for r in rows:
        arm, t, g = int(r['arm']), int(r['frame']), r['group']
        n = int(r['pixels'])
        key = (arm, t, g)
        require(key in want and key not in observed, 'invalid metrics table')
        counts = list(map(int, r['histogram'].split()))
        require(len(counts) == 256 and min(counts) >= 0 and sum(counts) == n and
                0 <= int(r['over']) <= n <= clip.ow*clip.oh, 'invalid residual count')
        require(all(0 <= float(r[k]) <= n*255.001 for k in ('gradient', 'temporal', 'live')),
                'invalid metric')
        observed[key] = r
    require(want == set(observed) and
            all(observed[key]['pixels'] == observed[0, key[1], key[2]]['pixels'] for key in want),
            'unmatched masks')
    result = {}
    for arm, name in enumerate(names):
        by_start = {}
        for start in (1, 8):
            if clip.frames <= start:
                continue
            part = {}
            for group in GROUPS:
                chosen = [observed[arm, t, group] for t in range(start, clip.frames)]
                n = sum(int(r['pixels']) for r in chosen)
                require(n > 0 or group != 'all', 'no matching pixels')
                if not n:
                    part[group] = None
                    continue
                counts = [0]*256
                for r in chosen:
                    for i, count in enumerate(r['histogram'].split()):
                        counts[i] += int(count)
                mean = {k: math.fsum(float(r[k]) for r in chosen)/n for k in ('temporal', 'gradient', 'live')}
                part[group] = dict(mean, pixels=n, over16_ppm=1e6*sum(int(r['over']) for r in chosen)/n,
                                   p95=next(i for i in range(256) if sum(counts[:i+1])*20 >= n*19))
            by_start[str(start)] = part
        result[name] = by_start
    return result


def evaluate(clip, source, images, folder, binary=None):
    program = HERE / 'consistency.cpp'
    if binary is None:
        binary = folder / 'consistency'
        subprocess.run(['/usr/bin/g++', '-std=c++17', '-O3', '-Wall', '-Wextra', '-Werror',
                        program, '-o', binary], check=True, cwd=folder,
                       env={'PATH': '/usr/bin', 'TMPDIR': str(folder)})
    stats = folder / 'consistency.csv'
    with stats.open('xb') as out:
        subprocess.run([binary, source, *images.values()], check=True, cwd=folder, stdout=out,
                       env={'PATH': '/usr/bin'})
    return {'source': digest(program), 'binary': digest(binary), 'csv': digest(stats),
            'order': list(images), 'luma': summary(stats, list(images), clip)}


def run(a):
    require(int(os.getenv('THOR_JOBS', '0')) >= 1, 'use host_slots.py')
    os.sched_setaffinity(0, sorted(os.sched_getaffinity(0))[-1:])
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    os.umask(0o077)
    for p in (a.source, a.bin, a.dlss, a.fsr4, a.output.parent):
        local(p)
        require(p.resolve() == p, 'absolute, direct paths required')
    require(a.output.parent.stat().st_uid == os.getuid() and not a.output.parent.stat().st_mode & 0o077
            and not a.output.is_relative_to(a.source) and not a.output.is_relative_to(a.bin),
            'use a separate private output')
    take, clip = source_info(a.source)
    build = load_build(a.bin)
    require({'zero', 'dlss', 'fsr4', 'recenter'} <= set(build['bin_sha256']) and
            digest(plain(a.dlss)) == PIN[RUNTIME], 'missing worker or different NGX runtime')
    require(not a.candidate or clip.pattern == 'rgss', 'controller comparison needs RGSS')
    require(shutil.disk_usage(a.output.parent).free >= (5 << 30) + (9 + len(a.candidate))*4*clip.frames*clip.ow*clip.oh,
            'insufficient disk')
    a.output.mkdir()
    report = {'schema': 1, 'truth': None, 'source': digest(a.source / 'take.json'), 'clip': vars(clip),
              'label': take['requested'], 'live_history': take['live_history'], 'build': build, 'arms': {},
              'active_sha256': take['input']['active.rgba'], 'repeats': a.repeats, 'complete': False}
    arms = report['arms']
    images = {'active': a.source / 'active.rgba'}

    def invoke(name, call):
        folder = a.output / name
        primary = call(folder)
        for i in range(1, a.repeats):
            other = a.output / f'{name}-repeat{i}'
            repeat = call(other)
            keys = ('rgba_sha256', 'provider', 'signals', 'model', 'settings', 'verdict', 'locked_total')
            require(all(primary.get(k) == repeat.get(k) for k in keys), f'nondeterministic {name}')
            primary.setdefault('confirmed', []).append(repeat['rgba_sha256'])
            # Keep one image and all logs for byte-identical observations.
            plain(other / 'out.rgba').unlink()
        arms[name] = primary
        images[name] = folder / 'out.rgba'
        print(name, primary['rgba_sha256'][:12], flush=True)

    if clip.pattern in ('off', 'rgss'):
        invoke('spatial', lambda p: run_zero(a.bin, clip, a.source, p, False, execute=isolated))
    if clip.pattern == 'rgss':
        invoke('zero', lambda p: run_zero(a.bin, clip, a.source, p, True, execute=isolated))
        for k, binary in enumerate(a.candidate):
            local(binary)
            name = f'candidate{k}'
            ident = digest(plain(binary))

            def variant(p, path=binary):
                def launch(out, args):
                    return isolated(out, [path, *args[1:]])
                return run_zero(a.bin, clip, a.source, p, True, execute=launch)

            invoke(name, variant)
            require(digest(binary) == ident, 'candidate changed')
            arms[name]['binary_sha256'] = ident
        target = a.output / 'center.rgba'
        subprocess.run([a.bin / 'recenter', a.source / 'current.txt', images['spatial'], target],
                       cwd=a.output, env={'PATH': '/usr/bin'}, check=True)
        arms['center'] = {'provider': 'Catmull-Rom recenter', 'rgba_sha256': verify_image(target, clip)}
        images['center'] = target
    for provider, lib in [('dlss', a.dlss), ('fsr4', a.fsr4)]:
        def vendor(p, key=provider, runtime=lib):
            return run_vendor(a.bin, key, runtime, clip, a.source, p, execute=isolated)
        invoke(provider, vendor)
        require(take['gpu'] in arms[provider]['gpu'], 'different GPU')
    report['metrics'] = evaluate(clip, a.source, images, a.output)
    require(source_info(a.source) == (take, clip) and load_build(a.bin) == build,
            'inputs or workers changed')
    report['complete'] = True
    with (a.output / 'report.json').open('x') as out:
        json.dump(report, out, indent=2, allow_nan=False)
    print('PASS private matched replay')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ('source', 'bin', 'dlss', 'fsr4', 'output'):
        parser.add_argument(arg, type=Path)
    parser.add_argument('--candidate', action='append', type=Path, default=[], help='additional Zero chain replay')
    parser.add_argument('--repeats', type=int, default=2, choices=(1, 2, 3))
    run(parser.parse_args())
