"""Compact numeric receipts from the private pilot and the Cycles cross-checks."""
import argparse
import json
import math
from pathlib import Path

from instrument import HERE, digest, require
from isolated import plain
from split import FRAMES, WINDOWS, summary, targets

COLUMNS = ('scene', 'arm', 'filter', 'alpha', 'gradient', 'change', 'over16_ppm', 'over32_ppm',
           'phase4_rms', 'alternating_rms', 'range16', 'one_step_extra16', 'eight_steps_extra16')
FOOTPRINT = ('scene', 'arm', 'group', 'pixels', 'mae', 'over16_ppm', 'residual', 'residual16_ppm')
VENDOR = {'zero': 'zero-accum', 'dlss': 'dlss-rgss', 'fsr4': 'fsr4-rgss'}
EDGE_COLUMNS = ['scene', 'arm', 'target', 'fit', 'group', 'pairs', 'old16', 'new16', 'relieved',
                'introduced', 'old32', 'new32', 'old_change', 'new_change']


def edges(scene, data, target):
    """Replay the same severe events by center contrast and valid prior history."""
    for name, modes in data['arms'].items():
        if name == 'zero':
            continue
        for fit, values in modes.items():
            if (target == 'minimum' and fit == 'raw') or 'regions' not in values:
                continue
            regions = values['regions']
            # regions.hpp joint bits. An edge is measured on the common
            # current centered image, independently of this arm's output.
            buckets = {int(k): v for k, v in regions['joint'].items()}
            require(all(0 <= k < 32 for k in buckets), 'invalid edge group')
            for label, test in (('all', lambda k: True),
                                ('edge-8', lambda k: k & 9 == 1),
                                ('edge-short', lambda k: k & 9 == 9),
                                ('edge-8-slow', lambda k: k & 25 == 1),
                                ('edge-8-fast', lambda k: k & 25 == 17),
                                ('edge-8-interior', lambda k: k & 15 == 1),
                                ('edge-8-boundary', lambda k: k & 9 == 1 and k & 6),
                                ('low-contrast', lambda k: not k & 1)):
                rows = [v for k, v in buckets.items() if test(k)]
                if not rows:
                    continue
                totals = [sum(column) for column in zip(*rows, strict=True)]
                n = totals[0]
                require(n > 0 and totals[1] + totals[4] == totals[2] + totals[3], 'unpaired event')
                yield [scene, name, target, fit, label, *totals[:7], totals[-2]/n, totals[-1]/n]


def profiles(scene, record, folder):
    """Time blocks on the same gradient setting used in the comparison."""
    labels = list(record['arms'])
    pairs = {name: {} for name in labels}
    for line in (folder / 'split.txt').read_text().splitlines():
        fields = line.split()
        if fields[0] == 'pair' and fields[2] == 'exact':
            name = labels[int(fields[1])]
            pairs[name][int(fields[3])] = (int(fields[4]), float(fields[5]))
    for name, rows_by_frame in pairs.items():
        if not rows_by_frame:
            continue
        blocks = []
        for start in (8, 12, 16, 20):
            n, change = map(math.fsum, zip(*(rows_by_frame[t] for t in range(start, start+4)), strict=True))
            blocks.append(change/n)
        buckets = record['arms'][name]['exact'].get('regions', {}).get('speed', {})
        speed = [buckets[str(i)][2]-buckets[str(i)][1] if str(i) in buckets else 0 for i in range(9)]
        yield [scene, name, *blocks, *speed]


def recheck(folder, data, minimum=False):
    labels = list(data['arms'])
    trace = plain(folder / 'split.txt')
    require(data['trace_sha256'] == digest(trace) and data['binary_sha256'] == digest(plain(folder / 'split')),
            'changed analysis or metric binary')
    ref = {}
    for line in trace.read_text().splitlines():
        fields = line.split()
        if fields[0] == 'pair' and fields[2] == 'raw':
            ref[labels[int(fields[1])], int(fields[3])] = tuple(map(float, fields[4:8]))
    require(len(ref) == len(labels)*len(FRAMES), 'missing raw pair')
    if {'dlss', 'fsr4'}.issubset(labels):
        goal = targets(ref, labels if minimum else ('dlss', 'fsr4'))
        require(all(math.isclose(goal[k], data['targets'][k], rel_tol=1e-12) for k in WINDOWS),
                'incorrect gradient target')
    require(summary(trace, labels, ref, data['targets']) == data['arms'], 'changed summary')


def rows(scene, data, minimum=False):
    for name, modes in data['arms'].items():
        for mode, item in modes.items():
            if (minimum and mode != 'exact') or not item.get('matched', True):
                continue
            late, tracks = item['late'], item['trajectory']
            group = item.get('regions')
            if name == 'zero':
                same = next(r[mode] for r in data['arms'].values() if 'regions' in r[mode])
                large = same['regions']['all']['0'][5]
            else:
                require(group is not None, 'no paired control')
                large = group['all']['0'][6]

            def gain(k, regions=group):
                if regions is None:
                    return 0
                if k not in regions['history']:
                    return None
                bucket = regions['history'][k]
                return bucket[2] - bucket[1]

            yield [scene, name, 'minimum' if minimum else mode, item.get('alpha'), late['gradient'],
                   late['change'], late['over16_ppm'], 1e6*large/late['n'], tracks['four_rms'],
                   tracks['alternating_rms'], tracks['phase_range16'], gain('1'), gain('8')]


def analyze(folders):
    index = HERE.parent / 'evidence'
    signed = json.loads((index / 'turbine/provenance.json').read_text())['captures']
    shots, candidates, lines, spatial, blocks = {}, {}, [], [], []
    pilot = index / 'longshot/pilot.json'
    controls = json.loads(pilot.read_text())['output']
    events = []
    for folder in folders:
        path = plain(folder / 'split.json')
        record = json.loads(path.read_text())
        scene = record.get('scene', 'pilot')
        require(scene not in shots, 'repeated case')
        recheck(folder, record)
        inputs = record['inputs']
        header = {'report_sha256': digest(path), 'inputs': {k: arm['rgba_sha256'] for k, arm in inputs.items()},
                  **{k: record[k] for k in ('receipt_sha256', 'trace_sha256', 'targets', 'source_sha256',
                                            'truth', 'binary_sha256')}}
        shots[scene] = header
        for name, arm in inputs.items():
            if scene == 'pilot' and name in controls:
                require(arm['rgba_sha256'] == controls[name], 'different public game control')
                continue
            if name in VENDOR:
                continue
            require(candidates.setdefault(name, arm['binary_sha256']) == arm['binary_sha256'],
                    'candidate changed across scenes')
        lines.extend(rows(scene, record))
        events.extend(edges(scene, record, 'vendor'))
        if scene == 'pilot':
            require(record['receipt_sha256'] == digest(pilot) and record['truth'] is None and
                    'zero' in inputs,
                    'different tuning sequence')
            if not record.get('minimum'):
                blocks.extend(profiles(scene, record, folder))
                continue
        else:
            proof = signed[scene]
            require(record['receipt_sha256'] == proof['report_sha256'] and
                    record['truth'] == proof['reference']['truth.rgba'] and
                    record['engine_sha256'] == proof['engine']['index_sha256'], 'different Cycles reference')
            for name, tag in VENDOR.items():
                require(inputs[name]['rgba_sha256'] == proof['results'][tag], 'different renderer output')
        cohort = record['minimum']
        recheck(folder / 'minimum', cohort, True)
        require(cohort['inputs'] == record['inputs'] and cohort['truth'] == record['truth'] and
                all(cohort['arms'][name]['raw'] == arm['raw'] for name, arm in record['arms'].items()),
                'changed cohort')
        header.update(minimum=cohort['targets'], minimum_trace_sha256=cohort['trace_sha256'])
        lines.extend(rows(scene, cohort, True))
        events.extend(edges(scene, cohort, 'minimum'))
        blocks.extend(profiles(scene, cohort, folder / 'minimum'))
        if scene == 'pilot':
            continue
        for name, groups in record['spatial'].items():
            n = groups['pure']['n']+groups['mixed']['n']
            require(n == record['arms'][name]['raw']['late']['n'], 'different pair coverage')
            for group, vals in groups.items():
                spatial.append([scene, name, group, vals['n'], vals['mae'], vals['over16_ppm'],
                                vals.get('residual'), vals.get('residual16_ppm')])
    return {'schema': 2, 'candidates': candidates, 'shots': shots, 'columns': COLUMNS, 'rows': lines,
            'footprint_columns': FOOTPRINT, 'footprints': spatial,
            'edge_columns': EDGE_COLUMNS, 'edges': events,
            'profile_columns': ['scene', 'arm', '8-11', '12-15', '16-19', '20-23', *range(9)],
            'profiles': blocks}


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('output', type=Path)
    p.add_argument('analyses', nargs='+', type=Path)
    args = p.parse_args()
    result = analyze(args.analyses)
    with args.output.open('x') as target:
        target.write('{\n')
        for i, (key, value) in enumerate(result.items()):
            if i:
                target.write(',\n')
            target.write(f'  "{key}": ')
            if key in ('rows', 'footprints', 'profiles', 'edges'):
                target.write('[\n    ' + ',\n    '.join(json.dumps(x, allow_nan=False) for x in value) + '\n  ]')
            else:
                target.write(json.dumps(value, allow_nan=False))
        target.write('\n}\n')
    print('PASS numeric controller record', digest(args.output))
