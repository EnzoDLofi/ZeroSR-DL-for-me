"""Recheck raw pilot inputs and summarize a retained split.py output without any GPU calls."""
import argparse
import json
from pathlib import Path

from instrument import digest, require
from isolated import plain
from split import GROUPS, read_inputs, summary, targets


def tabulate(folder, images, reference, inputs, proof, example):
    path = plain(folder / 'split.json')
    record = json.loads(path.read_text())
    trace = plain(folder / 'split.txt')
    names = list(record['arms'])
    require(record['truth'] is None and names[0] == 'zero' and example in names[1:] and
            record['receipt_sha256'] == proof and record['trace_sha256'] == digest(trace) and
            record['binary_sha256'] == digest(plain(folder / 'split')) and record['targets'] == targets(reference)
            and record['inputs'] == {k: inputs[k] for k in names} and set(names) <= set(images) and
            summary(trace, names, reference, record['targets']) == record['arms'], 'different analysis')
    columns = ['name', 'mode', 'blend', 'change', 'gradient', 'over16_ppm', 'over32_ppm',
               'jitter_slope', 'perpendicular_slope', 'four_rms', 'alternating_rms', 'phase_range16']
    rows, bins = [], []
    for name, arm in record['arms'].items():
        for mode, item in arm.items():
            require(item.get('matched', True), 'need complete fit for this condensed table')
            late = item['late']
            traj = item['trajectory']
            ref = record['arms'][example if name == 'zero' else name][mode]['regions']['all']['0']
            rows.append([name, mode, item.get('alpha'), late['change'], late['gradient'], late['over16_ppm'],
                         1e6*ref[5 if name == 'zero' else 6]/late['n'], late['jitter_slope'],
                         late['perpendicular_slope'], traj['four_rms'], traj['alternating_rms'],
                         traj['phase_range16']])
    detail = record['arms'][example]['exact']
    for group in sorted(GROUPS):
        for key, values in detail['regions'][group].items():
            bins.append([group, int(key), *values])
    return {'schema': 1, 'record_sha256': digest(path),
            **{k: record[k] for k in ('receipt_sha256', 'targets', 'truth', 'inputs', 'source_sha256',
                                      'binary_sha256', 'trace_sha256')},
            'columns': columns, 'rows': rows, 'tracks': detail['trajectory']['tracks'],
            'example': example, 'example_filter': 'exact', 'cluster': detail['cluster'],
            'region_columns': ['group', 'bin', *record['columns']], 'bins': bins}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for field in ('source', 'reference', 'receipt', 'analysis', 'output'):
        parser.add_argument(field, type=Path)
    parser.add_argument('--candidate', nargs=2, action='append', default=[], metavar=('NAME', 'DIRECTORY'))
    parser.add_argument('--example', required=True, help='candidate to include detailed exact-filter bins for')
    args = parser.parse_args()
    args.candidate = [(name, Path(path)) for name, path in args.candidate]
    report = tabulate(args.analysis, *read_inputs(args), args.example)
    with args.output.open('x') as dst:
        # One row per line for convenient local diffs.
        dst.write('{\n')
        for i, (key, value) in enumerate(report.items()):
            if i:
                dst.write(',\n')
            dst.write(f'  "{key}": ')
            if key in ('rows', 'bins'):
                dst.write('[\n    ' + ',\n    '.join(json.dumps(x, allow_nan=False) for x in value) + '\n  ]')
            else:
                dst.write(json.dumps(value, allow_nan=False))
        dst.write('\n}\n')
    print('PASS numeric split receipt', digest(args.output))
