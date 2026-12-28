"""Partition settled 1080p residuals after replay, without exposing references to the upscalers."""
import argparse
import csv
import json
import math
import os
import subprocess
import tempfile
from collections import defaultdict
from contextlib import ExitStack
from pathlib import Path

from build import HERE, digest
from clips import require
from controllers import compare_input, variant
from measure import CLASSES
from phase import HEADER as PHASE
from scales import SIZES, check_walk, dimensions, verify_metrics
from streams import checked
from summarize import write_table

PROGRAM = HERE / 'motion_bins.cpp'
ARMS = ('zero-accum', 'zero-center', 'dlss-rgss', 'fsr4-rgss')
KEYS = ('class', 'phase', 'speed', 'shape', 'history', 'halo')
SPEEDS = ('lt0.25', '0.25-1', '1-3', '3-8', '8-16', '16-32', 'ge32')
SHAPES = ('interior', 'seam', '1-3', '4-6', '7-8')
HISTORY = ('same', 'mixed', 'changed', 'outside')
PEAK = ('p0', 'p4', 'p8', 'p16', 'p32', 'p64')
DELTA = ('d0', 'd4', 'd8', 'd16', 'd32', 'd64')
COUNTS = ('n', 'absolute', 'rgb2', 'tracked', 'sharp', 'lost', 'worse', 'added', 'removed', *PEAK, *DELTA)
MOMENTS = ('y2', 'ht2', 'ha2', 'cross', 'signed_y', 'temporal2')
FIELDS = (*COUNTS, *MOMENTS)
METRICS = ('pixels', 'tracked', 'mae', 'psnr', 'severe_ppm', 'flicker', 'hf_ratio', 'detail', 'lost_fraction',
           'luma_rmse', 'bias', 'temporal16_ppm', 'temporal32_ppm')
HEADER = ('input', 'group', 'bin', 'arm', *METRICS, 'worse', 'added', 'removed', *PEAK, *DELTA)
GAP = ('input', 'group', 'bin', 'arm', 'versus', 'pixels', 'tracked', 'rgb_excess_share',
       'temporal_excess_share', 'severe_excess', 'temporal16_excess')


def compile_worker(destination):
    binary = destination / 'motion_bins'
    require(not binary.exists(), 'use a fresh target')
    subprocess.run(['g++', '-std=c++17', '-O2', '-Wall', '-Wextra', '-Werror', PROGRAM, '-o', binary],
                   check=True, env={'PATH': '/usr/bin', 'TMPDIR': str(destination.resolve())})
    return binary


def check_cell(key, values):
    cls, _phase, _speed, shape, history, halo = key
    require(all(0 <= i < limit for i, limit in zip(key, (8, 4, 7, 5, 4, 2), strict=True)) and
            not (halo and (cls == 3 or shape < 2)), 'invalid cell key')
    n, tracked = values['n'], values['tracked']
    require(n > 0 and all(values[k] >= 0 for k in COUNTS) and
            all(math.isfinite(values[k]) for k in MOMENTS) and
            sum(values[k] for k in PEAK) == n and sum(values[k] for k in DELTA) == tracked and
            tracked == (n if history < 2 else 0) and 0 <= values['lost'] <= values['sharp'] <= n and
            values['added'] + values['removed'] <= tracked and values['added'] <= values['worse'] <= tracked and
            values['absolute'] <= 3*255*n and values['rgb2'] <= 3*255**2*n and
            0 <= values['temporal2'] <= 511**2 * tracked and 0 <= values['y2'] <= 256**2 * n and
            0 <= values['ht2'] and 0 <= values['ha2'] and
            values['cross']**2 <= values['ht2']*values['ha2']*1.000001 + 1e-8,
            'invalid histogram or moment')


def tail(cell):
    return cell['d16'] + cell['d32'] + cell['d64']


def read_cells(path, arms):
    cells = {name: {} for name in arms}
    with path.open() as source:
        rows = csv.DictReader(source)
        require(rows.fieldnames == ['arm', *KEYS, *FIELDS], 'different histogram layout')
        for row in rows:
            i = int(row['arm'])
            key = tuple(int(row[k]) for k in KEYS)
            require(0 <= i < len(arms) and key not in cells[arms[i]], 'duplicate cell or invalid arm')
            values = {k: int(row[k]) if k in COUNTS else float(row[k]) for k in FIELDS}
            check_cell(key, values)
            cells[arms[i]][key] = values
    base = cells[arms[0]]
    require(base, 'empty histograms')
    for name, cohort in cells.items():
        require(base.keys() == cohort.keys(), 'different coverage')
        for key, values in cohort.items():
            original = base[key]
            require(all(values[k] == original[k] for k in ('n', 'tracked', 'sharp', 'ht2')) and
                    values['added'] - values['removed'] == tail(values) - tail(original) and
                    (name != arms[0] or not (values['added'] or values['removed'] or values['worse'])),
                    'changed support or inconsistent paired tail')
    return cells


def groups(key):
    cls, phase, speed, shape, history, halo = key
    yield 'all', 'all'
    yield 'class', CLASSES[cls]
    yield 'phase', str(phase)
    yield 'speed', SPEEDS[speed]
    yield 'shape', SHAPES[shape]
    yield 'previous', HISTORY[history]
    yield 'wire-distance', 'wire' if cls == 3 else 'adjacent' if halo else 'other'
    if cls == 3:
        yield 'wire-phase', str(phase)
        yield 'wire-speed', SPEEDS[speed]
        yield 'wire-shape', SHAPES[shape]
        yield 'wire-previous', HISTORY[history]
        yield 'wire-shape-previous', SHAPES[shape] + '/' + HISTORY[history]
        yield 'wire-shape-speed', SHAPES[shape] + '/' + SPEEDS[speed]


def reduce_cells(cells):
    totals = defaultdict(lambda: dict.fromkeys(FIELDS, 0))
    for key, values in cells.items():
        for group in groups(key):
            record = totals[group]
            for k in FIELDS:
                record[k] += values[k]
    return dict(totals)


def ratio(n, d):
    return n / d if d else None


def measures(v):
    n, live = v['n'], v['tracked']
    return {'pixels': n, 'tracked': live, 'mae': v['absolute']/(3*n),
            'psnr': 10*math.log10(3*n*255**2/v['rgb2']) if v['rgb2'] else None,
            'severe_ppm': 1e6*v['p64']/n, 'flicker': math.sqrt(v['temporal2']/live) if live else None,
            'hf_ratio': math.sqrt(v['ha2']/v['ht2']) if v['ht2'] and v['ha2'] else None,
            'detail': ratio(v['cross'], v['ht2']), 'lost_fraction': ratio(v['lost'], v['sharp']),
            'luma_rmse': math.sqrt(v['y2']/n), 'bias': v['signed_y']/n,
            'temporal16_ppm': ratio(1e6*tail(v), live), 'temporal32_ppm': ratio(1e6*(v['d32']+v['d64']), live)}


def compare_scores(totals, result):
    settled = result['settled']
    require({k for kind, k in totals if kind == 'class'} == set(settled['classes']), 'class drift')
    for cls, target in {'all': settled, **settled['classes']}.items():
        cell = totals['all' if cls == 'all' else 'class', cls]
        observed = measures(cell)
        for k in METRICS[:10]:
            a, b = observed[k], target[k]
            require(a == b or (None not in (a, b) and math.isclose(a, b, rel_tol=2e-7, abs_tol=1e-7)),
                    f'different raw {cls} {k}: {a} versus {b}')
        require(cell['p64'] == target['severe'] and cell['sharp'] == target['bright'] + target['dark'],
                'different class populations')
    for phase in range(4):
        frames = result['per_frame'][12 + phase::4]
        v = totals['phase', str(phase)]
        require(len(frames) == 3 and v['n'] == sum(r['pixels'] for r in frames) and
                v['tracked'] == sum(r['tracked'] for r in frames) and v['p64'] == sum(r['severe'] for r in frames)
                and math.isclose(v['temporal2'], sum((r['flicker'] or 0)**2*r['tracked'] for r in frames),
                                 rel_tol=2e-7, abs_tol=1e-7), 'wrong phase or paired coverage')


def rows(size, by_arm):
    table, gaps = [], []
    for name, totals in by_arm.items():
        for key, v in sorted(totals.items()):
            scored = measures(v)
            table.append([size, *key, name, *(scored[k] for k in METRICS),
                          *(v[k] for k in ('worse', 'added', 'removed', *PEAK, *DELTA))])
            if name in ARMS[1:]:
                continue
            for opponent in ARMS[1:]:
                other = by_arm[opponent]
                o = other[key]
                a, b = totals['all', 'all'], other['all', 'all']
                gaps.append([size, *key, name, opponent, v['n'], v['tracked'],
                             *(ratio(v[k] - o[k], a[k] - b[k]) for k in ('rgb2', 'temporal2')),
                             v['p64'] - o['p64'], tail(v) - tail(o)])
    return table, gaps


def class_cycles(size, images):
    support, output = {}, []
    parts = [CLASSES[:-1], ('same_footprint', 'mixed_footprint'), ('touched_hud', 'no_hud')]
    expected = {group for pair in parts for group in pair} | {'all'}
    for label, (_, name, record) in images.items():
        seen = set()
        for row in record['cycles']:
            values = dict(zip(PHASE, row, strict=True))
            group, mode = values['group'], values['contrast']
            n, area = values['tracks'], values['endpoint_pixels']
            require(name == values['arm'] and (group, mode) not in seen and 0 <= n <= area and
                    support.setdefault(group, (n, area)) == (n, area) and
                    values['gain'] == (1 if mode == 'raw' else record['settled']['match_gain']),
                    'wrong phase mask, contrast or controller')
            if n:
                require(math.isclose(values['fps4_rms']**2 + values['fps2_rms']**2,
                                     values['period4_rms']**2, abs_tol=1e-7) and
                        0 <= values['recurring_ppm'] <= 1e6, 'invalid periodic error')
            seen.add((group, mode))
            output.append([size, label, *row[1:]])
        require(seen == {(g, mode) for g in expected for mode in ('raw', 'matched')},
                'missing class or contrast phase records')
    for partition in parts:
        require(sum(support[g][0] for g in partition) == support['all'][0], 'missing phase tracks')
    return output


def check_controller(prior, record, prior_digest):
    result, settings = compare_input(record, dict(prior, report_sha256=prior_digest), False)
    build = record['build']
    scoring = build.get('scoring_bin_sha256', build['bin_sha256'])
    base = prior['results']['zero-accum']
    require(scoring['metrics'] == prior['build']['bin_sha256']['metrics'] and
            all(settings[k] == base['segments'][0][k] for k in ('grid', 'sharp')) and
            result['phase_sha256'] == base['phase_sha256'], 'changed controller controls or scoring')
    return result, (build['bin_sha256']['zero'], settings)


def analyze(args, size, data, prior_digest, binary, binding):
    base = args.captures / size
    images = {name: (base, name, data['results'][name]) for name in ARMS}
    for label, root in args.candidate:
        folder = root / size
        record = json.loads((folder / 'report.json').read_text())
        result, ident = check_controller(data, record, prior_digest)
        require(binding['candidates'].setdefault(label, ident) == ident, 'candidate changed across sizes')
        images[label] = (folder, 'zero-accum', result)
    records = binding['sizes'][size] = {'baseline': prior_digest, 'images': {}, 'reports': {}}
    refs = args.references if args.scene == 'station' else args.references / size / 'reference'
    trace = args.output / (size + '.csv')
    with tempfile.TemporaryDirectory(dir=args.output) as tmp, ExitStack() as stack:
        path = Path(tmp)
        for name in ('truth.rgba', 'id.bin', 'instance.u32', 'flow.bin'):
            stack.enter_context(checked(refs / name, path / name, data['reference'][name]))
        command = [binary, path, '1920', '1080']
        for label, (folder, name, result) in images.items():
            verify_metrics(folder, name, result)
            records['reports'][label] = digest(folder / 'report.json')
            records['images'][label] = result['sha256']
            target = path / (label + '.rgba')
            command.append(stack.enter_context(checked(folder / (name + '.rgba'), target,
                                                        result['sha256'], result.get('packed_sha256'))))
        with trace.open('x') as dest:
            subprocess.run(command, check=True, stdout=dest)
    records['joint_sha256'] = digest(trace)
    indexed = read_cells(trace, list(images))
    by_arm = {}
    for label, cells in indexed.items():
        totals = reduce_cells(cells)
        compare_scores(totals, images[label][2])
        by_arm[label] = totals
    return *rows(size, by_arm), class_cycles(size, images)


def main(args):
    require(int(os.getenv('THOR_JOBS', '0')) >= 1, 'use host_slots.py')
    names = [k for k, _ in args.candidate]
    require(len(names) <= 4 and len(set(names)) == len(names) and not set(names).intersection((*ARMS, 'truth')),
            'use up to four different controller names')
    proof = json.loads(args.proof.read_text())
    require(proof['common']['scene'] == args.scene, 'wrong comparison receipt')
    sizes = [dimensions(s) for s in (SIZES if args.scene == 'station' else SIZES[:3])]
    require(not args.only or args.only in sizes, 'unknown input size')
    runs = {}
    for size in sizes:
        path = args.captures / size / 'report.json'
        require(digest(path) == proof['captures'][size]['report_sha256'], 'changed control report')
        runs[size] = json.loads(path.read_text())
    check_walk(runs, args.scene)
    args.output.mkdir(mode=0o700)
    binary = compile_worker(args.output)
    binding = {'schema': 1, 'scene': args.scene, 'proof_sha256': digest(args.proof), 'sizes': {},
               'candidates': {}, 'worker_sha256': digest(binary), 'source_sha256': digest(PROGRAM),
               'driver_sha256': digest(HERE / 'motion_bins.py'), 'tables': {}}
    table, gaps, cycles = [], [], []
    for size, record in runs.items():
        if args.only and size != args.only:
            continue
        print('Scoring', args.scene, size, flush=True)
        a, b, c = analyze(args, size, record, proof['captures'][size]['report_sha256'], binary, binding)
        table.extend(a)
        gaps.extend(b)
        cycles.extend(c)
    require(binding['worker_sha256'] == digest(binary) and binding['source_sha256'] == digest(PROGRAM)
            and binding['proof_sha256'] == digest(args.proof), 'diagnostic changed during scoring')
    for name, header, values in (('histograms', HEADER, table), ('gaps', GAP, gaps),
                                 ('class_cycles', ('input', *PHASE), cycles)):
        path = args.output / (name + '.csv')
        write_table(path, header, values)
        binding['tables'][name] = digest(path)
    path = args.output / 'receipt.json'
    with path.open('x') as out:
        json.dump(binding, out, indent=2, sort_keys=True, allow_nan=False)
        out.write('\n')
    print('PASS matched histogram and score checks', digest(path))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for field in ('captures', 'references', 'proof', 'output'):
        parser.add_argument(field, type=Path)
    parser.add_argument('--scene', choices=('station', 'turbine'), default='station')
    parser.add_argument('--only', metavar='WIDTHxHEIGHT', help='score one source size from the full receipt')
    parser.add_argument('--candidate', type=variant, action='append', default=[], metavar='NAME=PATH')
    main(parser.parse_args())
