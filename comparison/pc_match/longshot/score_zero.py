"""Replay one temporal Zero binary against an earlier frozen RGSS comparison."""
import argparse
import csv
import json
import math
import os
import resource
import statistics
import sys
from pathlib import Path

from compare import evaluate, isolated, source_info
from instrument import HERE, digest, require
from isolated import local, plain

sys.path.insert(0, str(HERE.parent))
from clips import run_zero


def confidence(path):
    # The RGSS detector prints floor(winner percent) + the runner-up fraction.
    # Rounding of the stored half and of the text makes these approximate.
    rows = [line.split() for line in path.read_text().splitlines()]
    votes = [row for row in rows if len(row) == 8 and int(row[0]) >= 8]
    if not votes:
        return None
    shares = [float(row[7]) for row in votes]
    require(all(0 <= x <= 101 for x in shares), 'wrong phase vote')
    return {'frames': len(votes), 'rotated': sum(int(row[5]) != 0 for row in votes),
            'nonzero_vote': sum(int(row[6]) != 0 for row in votes),
            'mean_winner_pct': statistics.fmean(math.floor(v) for v in shares),
            'mean_runner_up_pct': statistics.fmean(100*(v-math.floor(v)) for v in shares)}


def blocks(path, index):
    with path.open() as f:
        data = {int(r['frame']): r for r in csv.DictReader(f)
                if int(r['arm']) == index and r['group'] == 'all' and int(r['frame']) >= 8}
    result = {}
    for t, r in data.items():
        i = (t-8)//4
        n, error, gradient = result.get(i, (0, 0, 0))
        result[i] = (n+int(r['pixels']), error+float(r['temporal']), gradient+float(r['gradient']))
    return result


def difference(reference, test, index):
    before, after = blocks(reference, index), blocks(test, 0)
    require(before.keys() == after.keys() and before, 'unmatched blocks')
    dt, dg = [], []
    for i in sorted(before):
        n, t, g = before[i]
        m, a, b = after[i]
        require(n == m and n, 'different valid pixels')
        dt.append((a-t)/n)
        dg.append((b-g)/n)
    return {'temporal': dt, 'gradient': dg, 'lower_change': sum(t < 0 for t in dt)}


def run(a):
    require(int(os.getenv('THOR_JOBS', '0')) >= 1, 'run under host_slots.py')
    os.sched_setaffinity(0, sorted(os.sched_getaffinity(0))[-1:])
    os.umask(0o077)
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    for p in (a.source, a.reference, a.binary, a.output.parent):
        local(p)
        require(p.resolve() == p, 'use direct absolute paths')
    require(not a.output.is_relative_to(a.source) and not a.output.is_relative_to(a.reference)
            and a.output.parent.stat().st_uid == os.getuid(), 'separate owner-controlled output required')
    take, clip = source_info(a.source)
    baseline = plain(a.reference / 'report.json')
    data = json.loads(baseline.read_text())
    scores = data['metrics']
    ref_csv, metric = plain(a.reference / 'consistency.csv'), plain(a.reference / 'consistency')
    require(clip.pattern == 'rgss' and clip.frames >= 12 and data['complete'] and
            data['source'] == digest(a.source / 'take.json') and data['label'] == 'rgss' and
            scores['csv'] == digest(ref_csv) and scores['binary'] == digest(metric) and
            scores['source'] == digest(HERE / 'consistency.cpp') and data['arms']['zero']['temporal'],
            'reference or scoring code changed')
    options = data['arms']['zero']
    ident = digest(plain(a.binary))
    a.output.mkdir(mode=0o700)

    def launch(folder, args):
        return isolated(folder, [a.binary, *args[1:]])

    out = a.output / 'zero'
    arm = run_zero(a.binary.parent, clip, a.source, out, True, options['sharp'], options['grid'],
                   execute=launch)
    metrics = evaluate(clip, a.source, {'zero': out/'out.rgba'}, a.output, metric)
    require(digest(a.binary) == ident and source_info(a.source)[0] == take, 'binary or input changed')
    late = metrics['luma']['zero']['8']['all']
    old = scores['luma']['zero']['8']['all']
    delta = {k: late[k]-old[k] for k in ('temporal', 'gradient', 'over16_ppm', 'live')}
    pairs = difference(ref_csv, a.output/'consistency.csv', scores['order'].index('zero'))
    votes = confidence(out / 'stdout.txt')
    report = {'schema': 1, 'source': data['source'], 'reference': digest(baseline),
              'binary_sha256': ident, 'candidate': arm, 'metrics': metrics, 'phase_vote': votes,
              'late_delta': delta, 'paired_blocks': pairs, 'truth': None}
    with (a.output / 'report.json').open('x') as f:
        json.dump(report, f, indent=2, allow_nan=False)
    if not a.retain:
        plain(out / 'out.rgba').unlink()
    print(json.dumps({'binary': ident[:12], 'late': late, 'delta': delta, 'locked': arm['locked_total'][-1],
                      'frames': clip.frames, 'phase_vote': votes, 'paired_blocks': pairs}, allow_nan=False))


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    for key in ('source', 'reference', 'binary', 'output'):
        p.add_argument(key, type=Path)
    p.add_argument('--retain', action='store_true', help='also keep the private reconstructed image stream')
    run(p.parse_args())
