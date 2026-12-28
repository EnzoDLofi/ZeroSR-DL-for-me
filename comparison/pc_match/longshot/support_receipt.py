"""Recheck and condense the joint footprint counts. No image streams or GPU required."""
import argparse
import csv
import json
import math
from pathlib import Path

import numpy as np
from instrument import HERE, digest, require
from isolated import plain
from motion_suite import recheck
from support import COLUMNS, DIMS, GROUPS, check_histograms

FIELDS = ('arm', 'group', 'bin', 'pixels', 'pairs', 'raw_spatial_mae', 'raw16', 'matched_spatial_mae',
          'matched16', 'matched32', 'introduced', 'relieved')


def load_counts(path, names):
    result = {(name, mode): np.zeros((math.prod(DIMS), len(COLUMNS)), dtype='f8')
              for name in names for mode in ('raw', 'minimum')}
    with path.open() as source:
        data = csv.DictReader(source)
        require(data.fieldnames == ['arm', 'mode', *GROUPS, *COLUMNS], 'different support layout')
        for r in data:
            joint = np.ravel_multi_index([int(r[k]) for k in GROUPS], DIMS)
            row = result[r['arm'], r['mode']][joint]
            require(row[0] == 0, 'duplicated support bin')
            row[:] = [float(r[k]) for k in COLUMNS]
            require(np.all(np.isfinite(row)) and np.all(row >= 0) and row[0] > 0 and
                    row[0] >= row[3] >= row[5] >= row[6] and row[2] <= row[0], 'invalid support counts')
    for values in result.values():
        require(np.array_equal(values[:, [0, 3]], result['zero', 'raw'][:, [0, 3]]),
                'different spatial and motion masks')
    return result


def condense(counts, names):
    class_index = np.unravel_index(np.arange(math.prod(DIMS)), DIMS)
    rows, proxy = [], []
    for i, label in enumerate(GROUPS):
        for code in range(DIMS[i]):
            subset = class_index[i] == code
            a = counts['zero', 'raw'][subset, 0].sum()
            if not a:
                continue
            for name in names:
                raw, same = (counts[name, mode][subset].sum(axis=0) for mode in ('raw', 'minimum'))
                rows.append([name, label, code, int(a), int(raw[3]), float(raw[1]/a), int(raw[5]),
                             float(same[1]/a), *map(int, same[5:9])])
            if label == 'proxy':
                shape = class_index[GROUPS.index('shape')]
                proxy.append([code, int(a), *[int(counts['zero', 'raw'][subset & (shape == n), 0].sum())
                                              for n in range(4)]])
    return rows, proxy


def run(a):
    data = plain(a.measurements / 'support.json')
    full = plain(a.measurements / 'support.csv')
    info = json.loads(data.read_text())
    inputs = plain(a.analysis / 'split.json')
    record = json.loads(inputs.read_text())
    supplied = plain(a.indices / 'instances.json')
    ids = json.loads(supplied.read_text())
    proof = json.loads((HERE.parent / 'evidence/turbine/provenance.json').read_text())['captures'][info['scene']]
    require(digest(full) == info['csv_sha256'] and digest(inputs) == info['analysis_sha256'] and
            digest(supplied) == info['instances_sha256'] and
            ids['input_index_sha256'] == info['input_index_sha256'] and
            record['inputs'] == info['inputs'] and record['scene'] == ids['scene'] == info['scene'] and
            record['receipt_sha256'] == proof['report_sha256'] and
            record['engine_sha256'] == ids['engine_sha256'] == proof['engine']['index_sha256'] and
            ids['sources'] == proof['engine']['sources']['rgss'], 'inconsistent support provenance')
    recheck(a.analysis, record)
    recheck(a.analysis / 'minimum', record['minimum'], True)
    names = list(info['inputs'])
    counts = load_counts(full, names)
    check_histograms(counts, record)
    table, proxy = condense(counts, names)
    scores = {name: {mode: record['arms'][name][mode]['late'] for mode in ('raw', 'exact')} for name in names}
    result = {**info, 'schema': 1, 'scores': scores, 'support_sha256': digest(data),
              'engine_sha256': ids['engine_sha256'],
              'instance_pass_sha256': ids['pass_sha256'], 'columns': FIELDS, 'proxy_shape': proxy}
    with a.output.open('x') as out:
        prefix = json.dumps(result, indent=2, allow_nan=False)
        out.write(prefix[:-2]+',\n  "rows": [\n    ')
        out.write(',\n    '.join(json.dumps(x, allow_nan=False) for x in table))
        out.write('\n  ]\n}\n')
    print('PASS matched support receipt', digest(a.output))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for field in ('analysis', 'indices', 'measurements', 'output'):
        parser.add_argument(field, type=Path)
    run(parser.parse_args())
