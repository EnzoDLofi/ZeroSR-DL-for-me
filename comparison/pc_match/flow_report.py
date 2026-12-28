"""Recompute per-class changes and export numerical evidence without pictures or logs."""
import argparse
import json
import math
import re
from pathlib import Path

from build import HERE, digest
from clips import require
from flow_control import FIELDS, SCENES, REPLACED, WARM, check, hashes, validate
from measure import CLASSES, summarize


def scores(stats):
    return {k: stats[k] for k in ('pixels', 'tracked', *FIELDS)}


def verify_rows(rows, item, clip):
    require(item['rows'] == digest(rows), 'score stream changed')
    frames = [json.loads(line) for line in rows.read_text().splitlines()]
    require([r['frame'] for r in frames] == list(range(24)), 'incomplete frame scores')
    for frame in frames:
        stats = frame['stats']
        require(len(stats) == len(CLASSES) and
                all(len(row) == 17 and all(math.isfinite(x) for x in row)
                    and 0 <= row[4] <= row[0] and 0 <= row[15] <= row[0] for row in stats)
                and sum(row[0] for row in stats[:-1]) == stats[-1][0] == clip['ow'] * clip['oh'],
                'bad per-class scores')
        require(len(frame['trail']) == 7 and
                all(len(row) == 3 and all(math.isfinite(x) for x in row)
                    and 0 <= row[2] <= row[0] for row in frame['trail']), 'bad reveal scores')
    stats = summarize(frames[WARM:])
    require(item['scores'] == stats, 'changed scores')
    return stats


def verify_arm(arm, item, clip, log):
    injected = arm not in ('unchanged', 'empty')
    validate(log, injected)
    require(item['inserted'] == (REPLACED if injected else 0)
            and item['cells'] == clip['iw'] * clip['ih'] * REPLACED // 4, 'partial replay')
    require(re.fullmatch('[0-9a-f]{64}', item['plane'] or '') if injected else item['plane'] is None,
            'invalid motion plane receipt')
    if arm in ('unchanged', 'empty', 'copy'):
        require(item['eligible'] == 0, 'control modified motion')


def export(root, receipt):
    record = root / 'diagnostic.json'
    require(digest(record) == receipt, 'changed diagnostic')
    result = json.loads(record.read_bytes())
    require(result['schema'] == 1 and hashes(root) == result['executables'], 'changed build')
    for key, expected in result['inputs']['study'].items():
        require(digest(HERE / key) == expected, 'changed analysis ' + key)
    require(set(result['scenes']) == set(SCENES), 'changed scenes')
    for scene, data in result['scenes'].items():
        truth = HERE / 'evidence' / scene.split('-')[0] / 'provenance.json'
        source = json.loads(truth.read_bytes())['captures'][scene]
        controls, = source['sources']['rgss']
        clip = controls['clip']
        expected = {**source['reference'], **controls['files']}
        require(set(data['streams']) == {'ledger.txt', 'in.rgba', 'truth.rgba', 'truth.rgb16f',
                                        'flow.bin', 'instance.u32', 'id.bin'} and
                all(expected[k] == sha for k, sha in data['streams'].items()), 'unpaired scene')
        data['provenance'] = digest(truth)
        values = data['arms']
        require(check(values) == data['changes'], 'unpaired measurements')
        for arm, item in values.items():
            verify_arm(arm, item, clip, (root / scene / (arm + '.log')).read_text())
            stats = verify_rows(root / scene / (arm + '.jsonl'), item, clip)
            item['scores'] = scores(stats)
            item['scores']['worst32'] = stats['worst32']
            if arm in ('visible', 'unchanged'):
                item['classes'] = {k: scores(v) for k, v in stats['classes'].items()}
    data = dict(receipt=receipt, export=digest(Path(__file__)), **result)
    return json.dumps(data, sort_keys=True, indent=2, allow_nan=False) + '\n'


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('root', type=Path)
    parser.add_argument('receipt')
    parser.add_argument('dest', type=Path)
    args = parser.parse_args()
    payload = export(args.root, args.receipt)
    with args.dest.open('x') as output:
        output.write(payload)
    print('Verified per-class motion measurements', digest(args.dest))
