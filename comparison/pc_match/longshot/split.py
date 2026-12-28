"""Check gradient-matched residuals and phase response on a private 24-frame RGSS take."""
import argparse
import csv
import json
import math
import os
import re
import resource
import subprocess
from contextlib import redirect_stdout
from pathlib import Path

from compare import source_info
from instrument import HERE, digest, require
from isolated import local, plain
from score_zero import run as score

FRAMES = range(8, 24)
WINDOWS = {'split': range(8, 16), 'exact': range(16, 24)}
BASE = ('active', 'spatial', 'zero', 'center', 'dlss', 'fsr4')


def frozen(folder, names, scores):
    path = plain(folder / 'consistency.csv')
    require(digest(path) == scores['csv'] and scores['order'] == list(names) and
            digest(HERE / 'consistency.cpp') == scores['source'], 'mismatched reference scores')
    data = {}
    with path.open() as f:
        for r in csv.DictReader(f):
            t, index = int(r['frame']), int(r['arm'])
            if t in FRAMES and r['group'] == 'all':
                key = names[index], t
                require(0 <= index < len(names) and key not in data and int(r['pixels']) > 0,
                        'duplicated or empty pair')
                data[key] = tuple(float(r[k]) for k in ('pixels', 'temporal', 'gradient', 'over'))
    require(set(data) == {(a, t) for a in names for t in FRAMES}, 'missing reference pair')
    return data


def targets(reference, arms=('dlss', 'fsr4')):
    def gradient(arm, window):
        n, _, g, _ = map(math.fsum, zip(*(reference[arm, t] for t in window), strict=True))
        return g/n
    return {k: min(gradient(arm, window) for arm in arms) for k, window in WINDOWS.items()}


def read_inputs(a):
    _, clip = source_info(a.source)
    proof = json.loads(plain(a.receipt).read_text())
    original = plain(a.reference / 'report.json')
    prior = json.loads(original.read_text())
    require(clip.pattern == proof['pattern'] == 'rgss' and proof['frames'] == clip.frames == 24 and
            proof['active_runtime'] and proof['graceful'] and proof['loopback_only'] and proof['read_only'] and
            digest(original) == proof['report_sha256'] and prior['complete'] and prior['truth'] is None and
            prior['source'] == proof['take_sha256'] == digest(plain(a.source / 'take.json')) and
            prior['metrics']['csv'] == proof['metrics_sha256'], 'mismatched 24-frame reference')
    images = {name: a.reference / name / 'out.rgba' for name in BASE}
    images.update(active=a.source / 'active.rgba', center=a.reference / 'center.rgba')
    reference = frozen(a.reference, BASE, prior['metrics'])
    inputs = {name: {'rgba_sha256': proof['output'][name]} for name in BASE}
    for name, path in a.candidate:
        require(name not in images and re.fullmatch('[a-z][a-z0-9_-]{0,24}', name), 'invalid candidate alias')
        record = plain(path / 'report.json')
        trial = json.loads(record.read_text())
        score = trial['metrics']
        arm = trial['candidate']
        require(trial['truth'] is None and trial['source'] == prior['source'] and
                trial['reference'] == proof['report_sha256'] and
                score['binary'] == prior['metrics']['binary'] and arm['temporal'] and
                all(arm[k] == prior['arms']['zero'][k] for k in ('provider', 'sharp', 'grid', 'recenter_option')),
                'candidate used different reference, metric or options')
        images[name] = path / 'zero/out.rgba'
        inputs[name] = {'rgba_sha256': arm['rgba_sha256'], 'binary_sha256': trial['binary_sha256'],
                        'report_sha256': digest(record), 'locked': arm['locked_total'][-1]}
        reference.update({(name, t): v for (_, t), v in frozen(path, ('zero',), score).items()})
    require(all(digest(plain(p)) == inputs[k]['rgba_sha256'] for k, p in images.items()),
            'different or missing image stream')
    return images, reference, inputs, digest(a.receipt)


def stats(rows):
    n, change, edge, severe, dot, scale, cross, perpendicular, power = map(math.fsum, zip(*rows, strict=True))
    require(0 <= severe <= n and n > 0 and 0 <= change <= n*255.001 and 0 <= edge <= n*255.001 and
            scale >= 0 and perpendicular >= 0 and power >= 0, 'invalid residual')
    return {'n': int(n), 'change': change/n, 'gradient': edge/n, 'over16_ppm': 1e6*severe/n,
            'jitter_slope': dot/scale if scale else None,
            'perpendicular_slope': cross/perpendicular if perpendicular else None,
            'jitter_cosine': dot/math.sqrt(power*scale) if power*scale else None}


def trajectory(values):
    n, p4, p2, within, lag1, lag4, swings = values
    require(0 <= swings <= n and n > 0 and min(p4, p2, within, lag1, lag4) >= 0 and
            p4+p2 <= within + 1e-5, 'invalid phase decomposition')
    return {'tracks': int(n), 'four_rms': math.sqrt(p4/n), 'alternating_rms': math.sqrt(p2/n),
            'within_rms': math.sqrt(within/n), 'lag1_rms': math.sqrt(lag1/n),
            'lag4_rms': math.sqrt(lag4/n), 'phase_range16': int(swings)}


def summary(path, names, reference, goal, *, independent=False):
    data = {}
    regions = {}
    clusters = {}
    for line in path.read_text().splitlines():
        tag, index, mode, *numbers = line.split()
        require(0 <= int(index) < len(names), 'wrong region id')
        key = names[int(index)], mode
        if tag == 'bin':
            group, bucket, *values = numbers
            bins = regions.setdefault(key, {}).setdefault(group, {})
            require(bucket not in bins and len(values) == 11, 'invalid bin')
            bins[bucket] = [*map(int, values[:9]), *map(float, values[9:])]
            continue
        if tag == 'cluster':
            require(key not in clusters and len(numbers) == 4, 'invalid cluster')
            clusters[key] = list(map(int, numbers))
            continue
        require(tag in ('pair', 'track', 'fit') and
                (mode in WINDOWS or (mode == 'raw' and tag != 'fit')), 'bad row')
        fields = tuple(map(float, numbers))
        label = (names[int(index)], mode, tag, fields[0] if tag == 'pair' else None)
        require(all(map(math.isfinite, fields)) and label not in data, 'invalid or duplicated row')
        data[label] = fields[1:] if tag == 'pair' else fields
    result = {}
    sizes = set()
    for arm in names:
        result[arm] = {}
        for mode in ('raw', *WINDOWS):
            entry = {}
            result[arm][mode] = entry
            if mode != 'raw':
                ok, alpha, original, blurred = data.pop((arm, mode, 'fit', None))
                require(ok in (0, 1) and 0 <= alpha <= 1, 'invalid fit')
                entry.update(matched=bool(ok), alpha=alpha, original=original, blurred=blurred)
                if not ok:
                    continue
            tracks = trajectory(data.pop((arm, mode, 'track', None)))
            sizes.add(tracks['tracks'])
            rows = {t: data.pop((arm, mode, 'pair', t)) for t in FRAMES}
            for t, row in rows.items():
                require(row[0] == reference['zero', t][0], 'changed mask')
                if mode == 'raw':
                    original = reference[arm, t]
                    if independent:
                        # Pairwise NumPy reduction and serial C++ summation differ by
                        # a few ULPs. Preserve exact pixel and severe counts.
                        require(row[0] == original[0] and row[3] == original[3] and
                                all(math.isclose(row[i], original[i], rel_tol=1e-12, abs_tol=1e-7)
                                    for i in (1, 2)), 'different reference signal or gradient')
                    else:
                        require(row[:4] == original, 'different raw pair or gradient')
            splits = {m: stats([rows[t] for t in window]) for m, window in WINDOWS.items()}
            if mode != 'raw':
                require(abs(splits[mode]['gradient']-goal[mode]) < .0001, 'gradient target missed')
            phases = [stats([rows[t] for t in FRAMES if t % 4 == k]) for k in range(4)]
            entry.update(early=splits['split'], late=splits['exact'], phase=phases, trajectory=tracks)
    require(not data and len(sizes) == 1, 'unmatched phase tracks')
    for name in names[1:]:
        for mode, entry in result[name].items():
            old = result['zero'][mode]
            if not entry.get('matched', True) or not old.get('matched', True):
                continue
            bins = regions.pop((name, mode))
            volume = clusters.pop((name, mode))
            verify_regions(bins, volume, old['late'], entry['late'])
            entry.update(regions=bins, cluster=volume)
    require(not regions and not clusters, 'unexpected regional measurements')
    return result


COLUMNS = ['pairs', 'old16', 'new16', 'relieved', 'introduced', 'old32', 'new32',
           'new16_with_neighbor', 'introduced_isolated', 'old_change_sum', 'new_change_sum']
GROUPS = {'all', 'frame', 'phase', 'speed', 'depth', 'edge', 'depth_ratio', 'flow_jump', 'history', 'joint'}


def verify_regions(bins, volume, old, late):
    require(set(bins) == GROUPS, 'missing region')
    all_values = bins['all']['0']
    n, a, b, _, gained, _, _, _, _, prior, now = all_values
    require(n == late['n'] == old['n'] and math.isclose(a*1e6/n, old['over16_ppm']) and
            math.isclose(b*1e6/n, late['over16_ppm']) and math.isclose(now/n, late['change']) and
            math.isclose(prior/n, old['change']), 'different region masks')
    total, occupied, top1, top5 = volume
    require(0 <= occupied <= min(gained, total) and 0 <= top1 <= top5 <= gained, 'bad tile counts')
    for group in bins.values():
        totals = map(math.fsum, zip(*group.values(), strict=True))
        require(all(math.isclose(v, w) for v, w in zip(totals, all_values, strict=True)), 'unbalanced groups')
        for r in group.values():
            m, x, y, lost, extra, p, q, neighbor, isolated, _, _ = r
            require(0 <= p <= x <= m and 0 <= q <= y <= m and 0 <= lost <= x and 0 <= neighbor <= y and
                    0 <= isolated <= min(extra, y-neighbor) and x+extra == y+lost, 'wrong transition counts')


def compile_split(folder):
    program = HERE / 'split.cpp'
    binary = folder / 'split'
    subprocess.run(['/usr/bin/g++', '-std=c++17', '-O3', '-Wall', '-Wextra', '-Werror',
                    program, '-o', binary], cwd=folder, check=True,
                   env={'PATH': '/usr/bin', 'TMPDIR': str(folder)})
    return binary


def measure(folder, source, center, images, reference, inputs, receipt_hash, *, cycles=False, minimum=False):
    executable = compile_split(folder)
    records = folder / 'split.txt'
    goal = targets(reference, {*images, 'dlss', 'fsr4'}) if minimum else targets(reference)
    names = list(images)
    require(names[0] == 'zero', 'control must be first')
    with records.open('x') as out:
        subprocess.run([executable, *(['--cycles'] if cycles else []), source, str(goal['split']), str(goal['exact']),
                        center,
                        *images.values()], cwd=folder, stdout=out, env={'PATH': '/usr/bin'}, check=True)
    scores = summary(records, names, reference, goal, independent=cycles)
    return {'schema': 1, 'receipt_sha256': receipt_hash, 'targets': goal,
            'truth': digest(source / 'truth.rgba') if cycles else None, 'arms': scores,
            'columns': COLUMNS, 'inputs': {name: inputs[name] for name in names},
            'trace_sha256': digest(records), 'binary_sha256': digest(executable),
            'source_sha256': {p: digest(HERE / p) for p in ('split.cpp', 'regions.hpp', 'surfaces.hpp')}}


def print_results(report):
    print('arm filter change gradient >=16ppm >=32ppm jitter_slope phase4_rms alternating_rms')
    for name, arm in report['arms'].items():
        for mode, data in arm.items():
            if not data.get('matched', True):
                print(name, mode, 'unmatched')
                continue
            group = data['late']
            track = data['trajectory']
            value = 'n/a'
            if 'regions' in data:
                row = data['regions']['all']['0']
                value = f'{1e6*row[6]/row[0]:.0f}'
            elif name == 'zero':
                for other in report['arms'].values():
                    if 'regions' in other[mode]:
                        row = other[mode]['regions']['all']['0']
                        value = f'{1e6*row[5]/row[0]:.0f}'
                        break
            slope = group['jitter_slope']
            print(name, mode, f"{group['change']:.4f}", f"{group['gradient']:.4f}",
                  f"{group['over16_ppm']:.0f}", value, f'{slope:.4f}' if slope is not None else 'n/a',
                  f"{track['four_rms']:.3f}", f"{track['alternating_rms']:.3f}")


def one_cpu():
    require(int(os.getenv('THOR_JOBS', '0')) >= 1, 'run under host_slots.py')
    # These are untimed quality diagnostics. Concurrent one-slot workers
    # should not all fight for the last allowed CPU.
    allowed = sorted(os.sched_getaffinity(0))
    os.sched_setaffinity(0, {allowed[os.getpid() % len(allowed)]})


def run(a):
    one_cpu()
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    os.umask(0o077)
    aliases = list(BASE)
    for name, _ in a.candidate + a.binary:
        require(name not in aliases and re.fullmatch('[a-z][a-z0-9_-]{0,24}', name), 'invalid alias')
        aliases.append(name)
    require(len(aliases) <= 24, 'too many arms')
    for path in (a.source, a.reference, a.receipt, a.output.parent, *(p for _, p in a.candidate+a.binary)):
        local(path)
        require(path.resolve() == path and (path == a.output.parent or not a.output.is_relative_to(path)),
                'use separate direct paths')
    require(a.output.parent.stat().st_uid == os.getuid() and not a.output.parent.stat().st_mode & 0o077,
            'use a private owner-only output')
    if a.binary:
        read_inputs(a)
    a.output.mkdir()
    for name, program in a.binary:
        directory = a.output / name
        with (a.output / f'{name}.log').open('x') as log, redirect_stdout(log):
            score(argparse.Namespace(source=a.source, reference=a.reference, binary=program,
                                     output=directory, retain=True))
        a.candidate.append((name, directory))
    all_images, reference, inputs, proof = read_inputs(a)
    order = ['zero', *(name for name, _ in a.candidate)]
    if a.all or len(order) == 1:
        order += [name for name in BASE if name != 'zero']
    images = {name: all_images[name] for name in order}
    report = measure(a.output, a.source, all_images['center'], images, reference, inputs, proof)
    if a.minimum:
        lower = a.output / 'minimum'
        lower.mkdir()
        cohort = measure(lower, a.source, all_images['center'], images, reference, inputs, proof, minimum=True)
        require(all(cohort['arms'][name]['raw'] == arm['raw'] for name, arm in report['arms'].items()),
                'changed inputs for common minimum')
        report['minimum'] = cohort
    require(read_inputs(a) == (all_images, reference, inputs, proof), 'inputs changed')
    with (a.output / 'split.json').open('x') as out:
        json.dump(report, out, indent=2, allow_nan=False)
        out.write('\n')
    for name, _ in a.binary:
        if not a.retain:
            path = plain(images[name])
            require(path.stat().st_nlink == 1 and digest(path) == inputs[name]['rgba_sha256'], 'image changed')
            path.unlink()
    print('Vendor target', report['targets'])
    print_results(report)
    if a.minimum:
        print('All-output target', report['minimum']['targets'])
        print_results(report['minimum'])


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for field in ('source', 'reference', 'receipt', 'output'):
        parser.add_argument(field, type=Path)
    parser.add_argument('--candidate', nargs=2, action='append', default=[], metavar=('NAME', 'DIRECTORY'))
    parser.add_argument('--binary', nargs=2, action='append', default=[], metavar=('NAME', 'CHAIN'))
    parser.add_argument('--retain', action='store_true', help='retain new candidate RGBA streams')
    parser.add_argument('--all', action='store_true', help='also show all shader and live controls')
    parser.add_argument('--minimum', action='store_true', help='also match the set including both providers')
    args = parser.parse_args()
    for key, value in vars(args).items():
        if isinstance(value, Path):
            setattr(args, key, Path(os.path.abspath(value)))
        if isinstance(value, list):
            setattr(args, key, [(name, Path(os.path.abspath(p))) for name, p in value])
    run(args)
