#!/usr/bin/env python3
"""Verify continuous camera identities and recompute transition tables from frame moments."""
from argparse import ArgumentParser
import json
from pathlib import Path

from build import HERE, digest
from clips import require
from measure import quality, summarize
from run import save
from summarize import FIELDS, write_table
from transition_workers import FOV, changes
from transitions import CASES, OPTICS, SCHEDULES, labels, paths, vendor_arms


def differences(a, b):
    return [i for i, (x, y) in enumerate(zip(a, b, strict=True)) if x != y]


def controls(cases):
    # Different input rolls must agree on camera, controls and timestamps.
    base, dark, drs = (cases[k] for k in ('fixed', 'exposure', 'drs'))
    for case in ('odd', 'half'):
        require(base['reference'] == cases[case]['reference'] and
                base['arms']['native']['sha256'] == cases[case]['arms']['native']['sha256'],
                'different truth at another ratio')
    require(drs['reference_frames'][:24] == base['reference_frames'], 'DRS changed target')
    step = list(range(8, 16))
    require(differences(base['reference_frames'], dark['reference_frames']) == step and
            all(base['reference'][k] == dark['reference'][k]
                for k in ('flow.bin', 'id.bin', 'instance.u32', 'coverage.r8')), 'wrong exposure target')
    for pattern in ('rgss', 'off'):
        a, b = (r['sources'][pattern][0] for r in (base, dark))
        require(differences(a['color_frames'], b['color_frames']) == step and
                {k for k in a['files'] if a['files'][k] != b['files'][k]} == {'in.rgba'},
                'motion, coverage or exposure input changed')
        for i, key in enumerate(('fixed', 'odd', 'half')):
            src = drs['sources'][pattern][i]
            short = cases[key]['sources'][pattern][0]
            require(src['color_frames'][:24] == short['color_frames'] and src['size'] == short['size'],
                    'DRS used a different source')
    for case in ('fixed', 'odd'):
        a, b = (cases[case]['sources'][k][0] for k in ('halton', 'ffx'))
        n = labels(case, 'ffx')[0].period
        require(differences(a['color_frames'], b['color_frames']) == list(range(n, 24)),
                'incorrect Halton wrap')


def audit(case, root):
    path = root / 'report.json'
    data = json.loads(path.read_text())
    require(data['complete'] and data['settings'] ==
            {**OPTICS, 'case': case, 'spp': 256, 'schedules': paths(case)}, 'wrong study')
    periods = ['rgss', 'off'] + (['halton', 'ffx'] if case in ('fixed', 'odd') else [])
    expected = {'native'}
    for prefix in paths(case):
        expected.update(f'{prefix}-zero-{p}' for p in ('rgss', 'off'))
    require(set(data['sources']) == set(periods), 'missing sequence')
    for pattern in periods:
        for name, provider, slots, opts in vendor_arms(case, pattern):
            expected.add(name)
            trace = data['arms'][name]['trace']
            require(trace['resets'] == (list(changes(slots)) if opts.get('reset') else [0]) and
                    trace['automatic'] == opts.get('automatic', False) and
                    trace['fov'] == opts.get('fov', FOV) and trace['signals'] == 'all reactive 1' and
                    trace['schedule'] == digest(root / (name + '-schedule.txt')), 'wrong provider schedule')
            if provider == 'fsr4':
                require(trace['model'] == {'passes_per_trace': 12, 'profile': 'exact',
                        'traced': 3, 'transfer': 'sRGB'} and trace['checked_frames'] == [0, 1, 2],
                        'different INT8 model or trace')
                if pattern == 'ffx':
                    require(trace['queried_period'] == labels(case, pattern)[0].period, 'wrong FFX cycle')
            else:
                require(trace['settings'][0].startswith('2 '), 'NGX mode differs')
    require(set(data['arms']) == expected, 'missing or unexpected reconstruction')
    return data, digest(path)


def windows(case, name):
    if case == 'drs':
        for start, end in ((0, 48), (0, 12), (12, 24), (24, 36), (36, 48)):
            yield f'{start}-{end-1}', range(start, end)
        if name.startswith('hold-'):
            for age, last in ((0, 1), (1, 4), (4, 7), (7, 12)):
                yield f'age{age}-{last-1}', [s+i for s in (12, 24, 36) for i in range(age, last)]
    else:
        yield '0-23', range(24)
        yield '12-23', range(12, 24)
        if case in ('fixed', 'exposure'):
            for a, b in ((0, 8), (8, 9), (9, 16), (16, 17), (17, 24)):
                yield f'{a}-{b-1}', range(a, b)


def tables(case, data, folder, records):
    count = len(data['reference_frames'])
    for name, result in data['arms'].items():
        raw = folder / (name + '.jsonl')
        require(digest(raw) == result['statistics'] and
                all(digest(folder / (name + '-' + k)) == sha for k, sha in result.get('logs', {}).items()),
                'changed scores or logs')
        rows = [json.loads(line) for line in raw.read_text().splitlines()]
        trace = result['trace']
        timings = trace.get('gpu_us')
        require(result['sha256'] == trace['rgba_sha256'] and [r['frame'] for r in rows] == list(range(count))
                and [quality(r['stats'][-1]) for r in rows] == result['per_frame'] and
                result['whole'] == summarize(rows) and result['settled'] == summarize(rows[12:]) and
                ((name == 'native' and timings is None) or len(timings) == count), 'changed metrics')
        locks = trace.get('locked_total')
        if locks is not None:
            locks = [a-b for a, b in zip(locks, [0, *locks[:-1]], strict=True)]
            require(set(locks) <= {0, 1}, 'lock counter jumped')
            if case == 'drs':
                require(trace['ledger'] == digest(folder / (name + '-ledger.txt')), 'different ledger')
        for slot, group in windows(case, name):
            m = summarize([rows[i] for i in group])
            locked = sum(locks[i] for i in group) if locks else None
            records.append([case, name, slot, len(group), locked, *(m[f] for f in FIELDS), *m['worst32']])


def candidate(case, folder, original, source, records):
    path = folder / 'report.json'
    rerun = json.loads(path.read_text())
    require(rerun['complete'] and rerun['previous_sha256'] == source and
            all(rerun[key] == original[key] for key in ('settings', 'driver', 'renderer',
                                                       'reference', 'reference_frames')),
            'different transition study or target')
    require(rerun['sources'] == {k: original['sources'][k] for k in ('off', 'rgss')},
            'different input streams')
    expected = {key for key in original['arms'] if '-zero-' in key}
    require(set(rerun['arms']) == expected, 'expected all Zero replays')
    build = rerun['build']
    for name in ('metrics', 'station-ev' if case == 'exposure' else 'station'):
        require(build['bin_sha256'][name] == original['build']['bin_sha256'][name],
                'different metric or renderer')
    if case == 'drs':
        sources = build['source_sha256']
        live = dict(sources['zero-drs'])
        live.pop('live_replay.h')
        require(live and sources['zero'] == live, 'different indexed worker')
    scores = []
    tables(case, rerun, folder, scores)
    for row in scores:
        row[1] = row[1].replace('-zero-', '-candidate-', 1)
    records.extend(scores)
    return build, {'report': digest(path), 'outputs': {k: v['sha256'] for k, v in rerun['arms'].items()}}


def main(root, out, contender=None):
    records, cases, reports, methods = [], {}, {}, {}
    trials, frozen = {}, None
    for case in CASES:
        data, reports[case] = audit(case, root / case)
        cases[case] = data
        tables(case, data, root / case, records)
        if contender:
            build, trials[case] = candidate(case, contender / case, data, reports[case], records)
            require(frozen is None or frozen == build, 'mixed candidates')
            frozen = build
        for arm, result in data['arms'].items():
            trace = result['trace']
            if 'gpu' in trace:
                key = arm.split('-')[1]
                new = {'gpu': trace['gpu'], 'version': trace['provider'],
                       'binary': trace['library']['binary_sha256']}
                require(methods.setdefault(key, new) == new, 'different runtime or GPU')
    controls(cases)
    a = cases['fixed']
    require(all(all(r[k] == a[k] for k in ('build', 'driver', 'renderer')) for r in cases.values()),
            'mixed tools or station drivers')
    out.mkdir(mode=0o700)
    csv = out / 'quality.csv'
    write_table(csv, ['case', 'arm', 'window', 'frames', 'locked', *FIELDS,
                      'worst_frame', 'worst32', 'tile_x', 'tile_y'], records)
    proof = {'schema': 1, 'quality_sha256': digest(csv), 'providers': methods,
             'scale_sha256': digest(HERE / 'evidence/scales/provenance.json'),
             'build': a['build']['bin_sha256'], 'driver': a['driver'], 'renderer': a['renderer'],
             'summarizer': digest(Path(__file__)), 'reports': reports, 'schedules': SCHEDULES,
             'inputs': {k: {p: [s['files'] for s in items] for p, items in r['sources'].items()}
                        for k, r in cases.items()},
             'reference': {k: r['reference'] for k, r in cases.items()},
             'outputs': {k: {p: item['sha256'] for p, item in r['arms'].items()} for k, r in cases.items()}}
    if contender:
        proof['candidate'] = {'build': frozen['bin_sha256'], 'cases': trials}
    save(out / 'provenance.json', proof)


if __name__ == '__main__':
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('root', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--candidate', type=Path, help='five previous-report Zero-only replay directories')
    args = parser.parse_args()
    main(args.root, args.output, args.candidate)
