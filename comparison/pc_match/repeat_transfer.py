"""Match an older uninstrumented post replay to the accepted-frame repeat study."""
import argparse
import json
import math
import os
from pathlib import Path
import re
import subprocess
import tempfile

import numpy as np

import repeat_pan as chart
from build import digest
from clips import require


def trace(stdout, stderr, post, expected):
    """The fixed worker prints voted labels and a cumulative lock count, not state_frame."""
    rows = [line.split() for line in stdout.splitlines() if line.strip()]
    require(len(rows) == chart.FRAMES, 'truncated frame trace')
    settled = 0
    labels = []
    for frame, row in enumerate(rows):
        require(len(row) in (5, 8) and row[:2] == [str(frame), str(frame % 4)],
                'dropped, reordered or relabelled frame')
        settled += len(row) == 8
        require(int(row[3]) == settled and math.isfinite(float(row[4])) and float(row[4]) >= 0,
                'invalid lock count or time')
        require(all(math.isfinite(float(v)) for v in row[5:]), 'nonfinite phase observation')
        labels.append(row[:4] + row[5:])
    counts = re.findall(r'^post_motion_sources=(\d+)$', stderr, re.M)
    require(settled == expected['locks'] and
            ((post and counts == [str(expected['post'])] and 0 < expected['post'] <= settled) or
             (not post and not counts and expected['post'] == 0)), 'unequal delivery')
    return labels


def decisions(left, right):
    # The last field of a voted row is support for the chosen phase.
    # A change to reconstruction can change support on the next draw.
    # Keep it, but compare the actual phase labels separately.
    def split(rows):
        return [(r[:-1], r[-1]) if len(r) == 7 else (r, None) for r in rows]
    a, b = split(left), split(right)
    require([r[0] for r in a] == [r[0] for r in b], 'changed public phase decisions')
    changes = [[i, la, lb] for i, ((_, la), (_, lb)) in enumerate(zip(a, b)) if la != lb]
    return dict(history=chart.receipt(json.dumps([r[0] for r in a]).encode()), support_changes=changes)


def cases(path, post):
    data = json.loads(path.read_bytes())
    required = [(shot, list(size)) for shot in chart.SHOTS for size in chart.SIZES]
    require(data['schema'] == 1 and data['program'] == digest(Path(chart.__file__)),
            'changed repeat renderer or scorer')
    require(set(data['workers']) == {'base', 'trial'} and len(set(data['workers'].values())) == 2,
            'expected paired, distinct diagnostics')
    require([(c['shot'], c['size']) for c in data['cases']] == required, 'incomplete repeat matrix')
    for c in data['cases']:
        require(c['post'] is post and set(c['arms']) == set(data['workers']), 'changed arms or mode')
        base, trial = (c['arms'][name] for name in ('base', 'trial'))
        require(all(base[k] == trial[k] for k in ('state', 'locks', 'post')),
                'changed diagnostic state')
        require(post or base == trial, 'off control changed')
    return data


def replay(worker, case, stream, ledger, reference, expected):
    w, h = case['size']
    ow, oh = chart.PANEL
    args = [worker, 'source.rgba', 'ledger.txt', 'output.rgba', f'size={w}x{h}', f'out={ow}x{oh}',
            'temporal=1', 'grid=any', 'sharp=0.0', 'ms=33', 'post_motion='+str(int(case['post']))]
    env = dict(os.environ, VK_LOADER_DEBUG='layer', VK_INSTANCE_LAYERS='VK_LAYER_KHRONOS_validation',
               VK_LAYER_ENABLES='VK_VALIDATION_FEATURE_ENABLE_SYNCHRONIZATION_VALIDATION_EXT')
    env.pop('ZERO_DIAGNOSTIC_FLOW', None)
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        stream.tofile(root/'source.rgba')
        (root/'ledger.txt').write_bytes(ledger)
        job = subprocess.run(args, env=env, cwd=root, timeout=180, capture_output=True, text=True)
        log = job.stdout + '\n' + job.stderr
        require(job.returncode == 0 and 'Inserted device layer "VK_LAYER_KHRONOS_validation"' in log
                and not any(k in log for k in ('ERROR | LAYER', 'VUID-', 'Validation Error',
                                              'SYNC-HAZARD', 'diagnostic_flow')),
                'failed replay, validation or flow check: ' + log[-480:])
        require(digest(root/'source.rgba') == case['source'] and digest(root/'ledger.txt') == case['labels'],
                'changed inputs during replay')
        phase = trace(job.stdout, job.stderr, case['post'], expected)
        require(digest(root/'output.rgba') == expected['output'], 'different ordinary and diagnostic pictures')
        rgba = np.fromfile(root/'output.rgba', dtype='u1').reshape(reference.shape)
        require(chart.score(rgba, reference, chart.SHOTS[case['shot']][1]) == expected['scores'],
                'different recomputed scores')
    return phase


def run(workers, reports):
    pins = {key: digest(f) for key, f in workers.items()}
    require(len(set(pins.values())) == 2, 'expected two fixed workers')
    hashes = {key: digest(f) for key, f in reports.items()}
    ledger = ''.join(f'{t} {t%4} {chart.PHASES[t%4][0]} {chart.PHASES[t%4][1]}\n'
                     for t in range(chart.FRAMES)).encode()
    diagnostics = None
    receipts = []
    for label, report in reports.items():
        data = cases(report, label == 'post')
        if diagnostics is None:
            diagnostics = data['workers']
        require(diagnostics == data['workers'], 'different instruments with motion disabled')
        for c in data['cases']:
            ref = chart.frames(c['shot'], chart.PANEL, False)
            src = chart.frames(c['shot'], tuple(c['size']), True)
            require((chart.receipt(ref), chart.receipt(src), chart.receipt(ledger)) ==
                    (c['reference'], c['source'], c['labels']), 'different source, labels or truth')
            rows = {arm: replay(program, c, src, ledger, ref, c['arms'][arm])
                    for arm, program in workers.items()}
            receipts.append(dict(shot=c['shot'], size=c['size'], mode=label,
                                 phase=decisions(rows['base'], rows['trial']),
                                 outputs={k: a['output'] for k, a in c['arms'].items()}))
            print(label, c['shot'], c['size'], 'both outputs matched', flush=True)
    require(pins == {key: digest(f) for key, f in workers.items()} and
            hashes == {key: digest(f) for key, f in reports.items()}, 'changed inputs')
    return dict(schema=1, verifier=digest(Path(__file__)), program=digest(Path(chart.__file__)),
                workers=pins, instruments=diagnostics, reports=hashes, receipts=receipts)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('base', 'trial', 'post', 'off', 'output'):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    require(not args.output.exists(), 'use a fresh output')
    result = run(dict(base=args.base.resolve(), trial=args.trial.resolve()), dict(post=args.post, off=args.off))
    with args.output.open('x') as dst:
        json.dump(result, dst, indent=2, allow_nan=False)
        dst.write('\n')
    print('Verified repeat transfer', digest(args.output))
