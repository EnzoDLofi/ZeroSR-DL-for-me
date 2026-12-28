"""Verify retained candidate evidence without a game, GPU, SDK or device."""
from argparse import ArgumentParser
import json
from pathlib import Path

from build import digest
from clips import require
from paired_meter import audit
from summarize import write_table


def load(path):
    return json.loads(path.read_text())


def check(root):
    from qualify import (PILOT, TURBINE, comparisons, engine_gate, path_gate, read, transition_gate)
    state = load(root / 'checks.json')
    require(state['complete'] and state['stage'] == 'complete' and state['pilot_receipt'] == PILOT,
            'unfinished comparison')
    require(all(sha == digest(root / (name + '.log')) for name, sha in state['stages'].items()),
            'different stage log')
    trial = state['candidate']
    post = trial['post_motion']
    report = load(root / 'station/report.json')
    build = report['build']
    require(post == state['post_motion'] and
            all(build['bin_sha256'][k] == v for k, v in trial['workers'].items()),
            'different candidate')
    pin = state.get('spatial_control')
    require(path_gate(root / 'station', post, state['station'], pin) == state['station'],
            'different station measurements')
    require(engine_gate(root / 'engine-trial', build, post, pin) == state['engine'],
            'different engine measurements')
    require(transition_gate(root / 'transitions', build, post) == state['transitions'],
            'different resize evidence')
    pilot = root / 'pilot'
    split = load(pilot / 'split.json')
    require(state['pilot']['split'] == digest(pilot / 'split.json') and split['truth'] is None and
            split['receipt_sha256'] == PILOT and split['inputs']['trial']['binary_sha256'] ==
            trial['workers']['zero'] and split['inputs']['trial']['report_sha256'] ==
            digest(pilot / 'trial/report.json'), 'different public pilot')
    for file in (root / 'probes/report.json', root / 'station/report.json',
                 *(root / 'engine-trial' / name / 'report.json' for name in read(TURBINE)['captures'])):
        observed = load(file)
        require(observed['complete'] and observed['build'] == build, 'mixed controllers')
    scores = comparisons(root, pin)
    require(state['quality'] == scores, 'changed scores')
    if state.get('timing_omitted') is True:
        require(state['timing'] is None and 'timing' not in state['stages'] and
                not (root / 'timing').exists(), 'inconsistent omission of timing')
        return state
    audit(root / 'timing')
    meter = load(root / 'timing/timing.json')
    require(meter['dispatch_us'] == state['timing']['dispatch_us'] and
            meter['shared'] == state['timing']['shared'] and not state['timing']['attributed']
            and meter['workers']['trial'] == trial['workers']['zero'] and
            meter['images']['trial'] == report['cases']['station-pan']['zero-accum']['display'],
            'different timing study')
    return state


def summary(state):
    arms = {}
    for name, row in state['quality'].items():
        for arm, item in row.items():
            obj = arms.setdefault(arm, {'observations': 0, 'adverse': {}, 'any_worse': []})
            obj['observations'] += 1
            if item['worse']:
                obj['any_worse'].append(name)
                for metric in item['worse']:
                    obj['adverse'].setdefault(metric, []).append(name)
    timings = state['timing']
    gpu = timings['dispatch_us'] if timings else None
    return {
        'candidate': state['candidate']['workers']['zero'],
        'paired_directions': arms,
        'pilot_has_truth': False,
        'unseen_game_takes_opened': 0,
        'balanced_trial_to_baseline': {
            w: {k: gpu['trial'][w][k] / gpu['baseline'][w][k] for k in ('median', 'p95')}
            for w in ('probe', 'late')} if gpu else None,
        'vendor_repeats_with_drift': len(timings['drift']) if timings else None,
        'isolated_energy_or_display_latency': False,
    }


def files(root):
    # Bind every retained report and raw numeric observation. Do not hash
    # arbitrary user folders, the archive or another comparison.
    return {str(p.relative_to(root)): digest(p) for p in sorted(root.rglob('*'))
            if p.is_file() and p.suffix in ('.csv', '.json', '.jsonl', '.txt', '.log')
            and p != root / 'verification.json'}


def verify(root, expected):
    path = root / 'verification.json'
    require(digest(path) == expected, 'different public run receipt')
    proof = load(path)
    require(proof['files'] == files(root), 'different retained records')
    require(proof['summary'] == summary(check(root)), 'changed public result')
    print('Verified public comparison', expected)


def close(root):
    state = check(root)
    keys = ('psnr', 'flicker', 'severe_ppm', 'matched_luma_rmse', 'matched_hf_rmse', 'lost_fraction')
    table = [[name, arm, *(row['delta'].get(k) for k in keys), ' '.join(row['worse'])]
             for name, conditions in state['quality'].items() for arm, row in conditions.items()]
    write_table(root / 'deltas.csv', ['condition', 'reference', *keys, 'worse'], table)
    coverage = [[suite, name, entry['locked'], entry['enhanced']]
                for suite in ('station', 'engine', 'transitions')
                for name, entry in state[suite].items()]
    coverage.append(['game', 'pilot', state['pilot']['locked'], state['pilot']['enhanced']])
    for name, variants in state['probes'].items():
        coverage.extend(['probe', name + '/' + k, v['locked'], v['enhanced']] for k, v in variants.items())
    write_table(root / 'coverage.csv', ['suite', 'condition', 'locked', 'enhanced'], coverage)
    receipt = root / 'verification.json'
    with receipt.open('x') as stream:
        json.dump({'files': files(root), 'summary': summary(state)}, stream,
                  sort_keys=True, indent=2, allow_nan=False)
    verify(root, digest(receipt))


if __name__ == '__main__':
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('root', type=Path)
    parser.add_argument('--verify', help='printed digest of the completed public comparison')
    args = parser.parse_args()
    if args.verify:
        verify(args.root, args.verify)
    else:
        close(args.root)
