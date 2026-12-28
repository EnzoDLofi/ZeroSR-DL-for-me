"""Compare two verified public post trials against a shared set of products and controls."""
import argparse
import csv
import hashlib
import json
from decimal import Decimal
from pathlib import Path
from statistics import mean

from clips import require


FIELDS = ('psnr', 'flicker', 'severe_ppm', 'matched_luma_rmse', 'matched_hf_rmse', 'lost_fraction')
REFERENCES = ('precision-zero-accum', 'gradient-zero-accum', 'dlss-rgss', 'fsr4-rgss')


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load(root):
    index = json.loads((root / 'index.json').read_text())
    for name in ('coverage.csv', 'deltas.csv', 'rows.csv', 'meter.json', 'world.csv'):
        require(digest(root / name) == index['assets'][name], 'changed public evidence ' + name)
    meter = json.loads((root / 'meter.json').read_text())
    require(meter['workers']['trial'] == index['fixed'] and meter['drift_runs'] == 0,
            'unverified fixed worker or vendor drift')
    with (root / 'coverage.csv').open() as f:
        cameras = [r for r in csv.DictReader(f) if r['suite'] in ('station', 'engine')]
    names = {r['condition'] for r in cameras}
    require(len(cameras) == len(names) == 23 and
            all((r['locked'], r['enhanced']) == ('17', '14') for r in cameras), 'unequal post delivery')
    data = {}
    with (root / 'deltas.csv').open() as f:
        for r in csv.DictReader(f):
            key = (r['condition'], r['reference'])
            if key[0] in names and key[1] in REFERENCES:
                require(key not in data, 'duplicate condition')
                data[key] = tuple(Decimal(r[k]) for k in FIELDS)
                require(all(v.is_finite() for v in data[key]), 'nonfinite public metric')
    require(set(data) == {(n, r) for n in names for r in REFERENCES}, 'missing matched arm')
    return index, sorted(names), data


def operands(root, expected):
    """Keep measured values before subtracting and printing seven-digit differences."""
    from qualification_report import verify
    from qualify import PRECISION_PIN, rows
    verify(root, expected)
    require(json.loads((root / 'checks.json').read_bytes())['spatial_control'] == PRECISION_PIN,
            'missing second precision control')
    data = {}
    for name in ('station', 'engine'):
        for row in rows(root / name / 'quality.csv'):
            if name == 'station' and row['arm'] != 'zero-accum':
                continue
            if name == 'engine' and (row['controller'] != 'trial' or row['window'] != 'settled'):
                continue
            require(row['case'] not in data, 'duplicate measurement')
            data[row['case']] = [row[k] for k in FIELDS]
    require(len(data) == 23, 'missing measurements')
    return dict(receipt=expected, scores=data)


def measured_changes(folder, index, names, a, b):
    """Recompute four public differences per worker, then subtract the scores once."""
    from qualify import ARCHIVE, GRADIENT_PIN, PRECISION_PIN, TURBINE, rows, spatial_controls
    path = folder / 'scores.json'
    require(digest(path) == index['assets'][path.name], 'changed trial measurements')
    packet = json.loads(path.read_bytes())
    first = spatial_controls(PRECISION_PIN)
    second = spatial_controls(GRADIENT_PIN)
    controls = {(r['case'], r['arm']): r for src in (ARCHIVE, TURBINE.parent)
                for r in rows(src / 'quality.csv') if r['arm'] in REFERENCES}
    numbers = []
    for arm, table in (('peer', a), ('public', b)):
        data = packet[arm]
        require(data['receipt'] == index['receipts'][arm] and sorted(data['scores']) == names,
                'wrong comparison receipt or shots')
        values = {}
        for name in names:
            scores = tuple(Decimal(v) for v in data['scores'][name])
            require(len(scores) == len(FIELDS) and all(v.is_finite() for v in scores),
                    'wrong measurement size or value')
            for ref in REFERENCES:
                if ref in ('dlss-rgss', 'fsr4-rgss'):
                    baseline = controls[name, ref]
                else:
                    src = first if ref == 'precision-zero-accum' else second
                    baseline = src[name]['zero-accum']['quality']
                # Match qualify.difference and summarize.write_table in order.
                printed = tuple(Decimal(format(float(v) - float(baseline[k]), '.7g'))
                                for k, v in zip(FIELDS, scores))
                require(printed == table[name, ref], 'different reference deltas for ' + name)
            values[name] = scores
        numbers.append(values)
    left, right = numbers
    return {k: tuple(v - u for u, v in zip(left[k], right[k])) for k in names}


def compare(prior, trial):
    left, names, a = load(prior)
    right, matched, b = load(trial)
    require(right['peer'] == left['fixed'] != right['fixed'] and
            right['receipts']['peer'] == left['receipts']['public'], 'mismatched peer')
    require(left['control'] == right['control'] and names == matched and
            left['assets']['coverage.csv'] == right['assets']['coverage.csv'], 'changed controls or coverage')
    if 'scores.json' in right['assets']:
        return measured_changes(trial, right, names, a, b)
    pairs = {}
    for name in names:
        checks = {tuple(y - x for x, y in zip(a[name, ref], b[name, ref])) for ref in REFERENCES}
        require(len(checks) == 1, 'different reference deltas for ' + name)
        pairs[name], = checks
    return pairs


def report(pairs):
    for i, k in enumerate(FIELDS):
        values = [row[i] for row in pairs.values()]
        gains = sum(x > 0 if k == 'psnr' else x < 0 for x in values)
        print(f'{k:18} {mean(values):+.8f}   improved {gains:2d}   tied {values.count(0):2d}   '
              f'low {min(values):+.8f}   high {max(values):+.8f}')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('prior', type=Path)
    parser.add_argument('trial', type=Path)
    args = parser.parse_args()
    report(compare(args.prior, args.trial))
