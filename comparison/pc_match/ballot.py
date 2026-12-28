#!/usr/bin/env python3
"""Read a completed motion review alongside its separate answer key, locally."""
from argparse import ArgumentParser
import json
from pathlib import Path

from clips import require


def read_votes(key, ballot):
    require(ballot['id'] == key['id'] and ballot['pairs'] == key['order'], 'different review')
    rows = ballot['answers']
    require(len(rows) == len(key['order']), 'incomplete review')
    frames = key['settings']['frames']
    results = []
    for i, (row, pair) in enumerate(zip(rows, key['order'], strict=True), 1):
        require(row['pair'] == i and row['choice'] in ('A', 'B', 'equal'), 'invalid choice')
        require(all(type(row[k]) is int for k in ('displayedSteps', 'distinct', 'skipped')) and
                row['displayedSteps'] >= frames and 0 < row['distinct'] <= frames and row['skipped'] >= 0,
                'invalid playback record')
        a, b = (key['tracks'][name]['arm'] for name in pair)
        require([a, b] == key['pairs'][i-1], 'inconsistent key')
        clean = row['distinct'] == frames and not row['skipped']
        extra = {}
        if 'viewing' in key:
            require(key['viewing'] == 'full-loops-v1', 'unsupported viewing protocol')
            # Earlier drops remain in the record, but the viewer automatically
            # starts another pass after an interruption and before accepting votes.
            require(row.get('loops') == [{'side': side, 'steps': frames, 'missed': 0} for side in 'AB']
                    and row['displayedSteps'] >= 2 * frames and row['distinct'] == frames,
                    'missing complete separate passes')
            issues = row.get('issues')
            options = {'Shimmer', 'Lost detail', 'Trails', 'Broken edges', 'HUD noise'}
            require(type(issues) is list and len(issues) == 2 and
                    all(type(group) is list and all(type(x) is str and x in options for x in group)
                        and len(set(group)) == len(group) for group in issues), 'invalid defects')
            extra['issues'] = {a: issues[0], b: issues[1]}
            clean = True
        choice = {'A': a, 'B': b, 'equal': 'no preference'}[row['choice']]
        results.append({'pair': i, 'A': a, 'B': b, 'choice': choice, 'skipped': row['skipped'],
                        'distinct': row['distinct'], 'repeat_viewing': not clean, **extra})
    return results


if __name__ == '__main__':
    p = ArgumentParser(description=__doc__)
    p.add_argument('key', type=Path)
    p.add_argument('choices', type=Path)
    args = p.parse_args()
    print(json.dumps(read_votes(json.loads(args.key.read_text()), json.loads(args.choices.read_text())),
                     indent=2))
