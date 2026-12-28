"""Recheck a public worker pair's repeat charts and print the measured changes."""
import argparse
from hashlib import sha256
import json
import math
import re
from pathlib import Path

from build import digest
from clips import require
import repeat_pan as chart
import repeat_transfer
from trial_delta import compare


def shader_diff(index):
    override = index['override']
    fragment = ('\n'.join(override['diff']) + '\n').encode('ascii')
    require(sha256(fragment).hexdigest() == override['patch'], 'changed shader difference')
    return fragment


def study(base, trial):
    compare(base, trial)
    index = json.loads((trial / 'index.json').read_text())
    shader_diff(index)
    for name in ('transferred.json', 'repeat-post.json', 'repeat-off.json'):
        require(digest(trial / name) == index['assets'][name], 'changed repeat artifact')
    data = json.loads((trial / 'transferred.json').read_text())
    require(data['schema'] == 1 and data['verifier'] == digest(Path(repeat_transfer.__file__))
            and data['program'] == digest(Path(chart.__file__)), 'changed repeat tools')
    require(data['workers'] == {'base': index['peer'], 'trial': index['fixed']},
            'different public workers')
    table, support = [], 0
    it = iter(data['receipts'])
    signals = {}
    for mode in ('post', 'off'):
        path = trial / ('repeat-'+mode+'.json')
        run = repeat_transfer.cases(path, mode == 'post')
        require(data['instruments'] == run['workers'] and data['reports'][mode] == digest(path),
                'different instrumented workers or reports')
        for c in run['cases']:
            proof = next(it, None)
            require(proof and proof['mode'] == mode and all(proof[k] == c[k] for k in ('shot', 'size'))
                    and proof['outputs'] == {k: a['output'] for k, a in c['arms'].items()},
                    'missing or changed replay')
            tag = (c['shot'], *c['size'])
            inputs = tuple(c[k] for k in ('reference', 'source', 'labels'))
            require(signals.setdefault(tag, inputs) == inputs, 'different repeat inputs')
            require(re.fullmatch('[a-f0-9]{64}', proof['phase']['history']), 'bad decision hash')
            changes = proof['phase']['support_changes']
            stamps = [frame for frame, _, _ in changes]
            require(sorted(set(stamps)) == stamps and
                    all(0 <= i < chart.FRAMES and a != b and
                        all(math.isfinite(float(v)) for v in (a, b)) for i, a, b in changes),
                    'bad support trace')
            require(not changes or mode == 'post', 'changed support with motion disabled')
            support += len(changes)
            base_arm, trial_arm = (c['arms'][key] for key in ('base', 'trial'))
            require(base_arm['locks'] == 17 and base_arm['post'] == (14 if mode == 'post' else 0),
                    'unexpected lock or motion count')
            if mode == 'post':
                for k in chart.REGIONS:
                    a, b = (x['scores'][k] for x in (base_arm, trial_arm))
                    fields = ('error', 'change', 'peak', 'severe')
                    require(all(math.isfinite(x[m]) and x[m] >= 0 for x in (a, b) for m in fields),
                            'invalid repeat score')
                    table.append((*tag, k, *(b[m] - a[m] for m in fields)))
    require(next(it, None) is None, 'extra replay')
    return table, support


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('base', type=Path)
    parser.add_argument('trial', type=Path)
    parser.add_argument('--write-patch', type=Path, help='extract the exact trial patch to a new file')
    args = parser.parse_args()
    rows, changes = study(args.base, args.trial)
    if args.write_patch:
        patch = shader_diff(json.loads((args.trial / 'index.json').read_bytes()))
        with args.write_patch.open('xb') as out:
            out.write(patch)
    print(changes, 'changes in vote support with the same phase decisions')
    print('       shot       size      band    error   change     peak   severe')
    for shot, w, h, k, err, change, peak, severe in rows:
        print(f'{shot:11} {w:4}x{h:<4} {k:>9} {err:+8.3f} {change:+8.3f} {peak:+8.3f} {severe:+8}')
