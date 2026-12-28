"""Measure sensitivity to shot, class, phase and repeat without treating nearby frames as trials."""
from argparse import ArgumentParser
import csv
import json
import os
from pathlib import Path
from statistics import fmean, median

from build import digest
from clips import require
from measure import summarize
from paired_meter import ARMS, ORDER, WINDOWS
from path_check import ARCHIVE
from post_mode import usage
from qualification_report import verify
from qualify import TURBINE, read, spatial_controls
from summarize import PRIMARY, ci6, write_table

CONTROL = {'zero': 'zero-accum', 'dlss': 'dlss-rgss', 'fsr4': 'fsr4-rgss'}
WORLD = TURBINE.parent.parent / 'world/provenance.json'
WORLD_SPATIAL = '1d5c45d6a33c792725f811af30e8816e4a2a7106450aba2447c0d344fe8e5378'
PARTS = {'startup': (0, 7), 'onset': (7, 12), 'settled': (12, 24),
         'cycle1': (12, 16), 'cycle2': (16, 20), 'cycle3': (20, 24)}
QUALITY = ['pixels', 'bright', 'dark', 'tracked', 'psnr', 'severe_ppm', 'flicker', 'detail',
           'bright_error', 'dark_error', 'lost_fraction', 'matched_luma_rmse', 'matched_hf_rmse']


def paired(controls, trial):
    """Each coordinate is one repeat median. Do not resample individual frames."""
    require(len(controls) == len(trial) == len(ORDER), 'incomplete repeat blocks')
    pairs = [t/c for c, t in zip(controls, trial, strict=True)]
    leave = [median(pairs[:i] + pairs[i+1:]) for i in range(len(pairs))]
    return {'ratios': pairs, 'median': median(pairs), 'range': [min(pairs), max(pairs)],
            'leave_one_out': leave, 'above_one': sum(x > 1 for x in pairs)}


def timing(public, state):
    if state.get('timing_omitted'):
        return None
    spans = read(public / 'timing/endpoints.json')['trials']
    dispatch = state['timing']['dispatch_us']
    result = {}
    for arm in ARMS:
        if arm == 'trial':
            continue
        common = []
        for i, order in enumerate(ORDER):
            mhz = [spans[4*i + order.index(key)][which]['graphics_mhz']
                   for key in (arm, 'trial') for which in ('before', 'after')]
            if len(set(mhz)) == 1 and mhz[0]:
                common.append((i, mhz[0]))
        result[arm] = {}
        for window in WINDOWS:
            block = paired(dispatch[arm][window]['round_medians'], dispatch['trial'][window]['round_medians'])
            block['common_endpoint_clock'] = [[i, mhz, block['ratios'][i]] for i, mhz in common]
            result[arm][window] = block
    return result


def observations(path, record):
    """Confirm the full frame sums reproduce the signed archive or the sealed trial scores."""
    if 'statistics' in record:
        require(digest(path) == record['statistics'], 'different frame statistics')
    frames = [json.loads(s) for s in path.read_text().splitlines()]
    require([r['frame'] for r in frames] == list(range(24)) and
            summarize(frames[12:]) == record['settled'], 'different settled statistics')
    if 'whole' in record:
        require(summarize(frames) == record['whole'], 'different startup statistics')
    return frames


def world_record(folder, prior, worker, enhanced):
    """Bind scene, worker and delivery before any comparison or control extraction."""
    current = read(folder / 'report.json')
    require(current['complete'] and current['build']['bin_sha256']['zero'] == worker and
            current['previous_report_sha256'] == prior['report_sha256'] and
            all(current[k] == prior[k] for k in ('textures', 'settings', 'reference')) and
            all(current['sources'][p] == prior['sources'][p] for p in ('rgss', 'off')),
            'different held scene or worker')
    for method in ('zero-current', 'zero-center', 'zero-accum'):
        arm = current['results'][method]
        trace, = arm['segments']
        require(trace['temporal'] == (method == 'zero-accum') and trace['grid'] == 'any' and
                trace['sharp'] == 0 and not trace['recenter_option'], 'unexpected held scene method')
        usage(folder / (method + '-stderr.txt'), enhanced, 24, temporal=trace['temporal'])
    return current


def world_spatial(pin):
    if pin is None:
        return None
    spatial_controls(pin)
    path = WORLD.parent / 'spatial.json'
    require(digest(path) == WORLD_SPATIAL, 'different held scene controls')
    control = read(path)
    require(control['world'] == digest(WORLD) and pin in control['controls'],
            'different held scene reference or control')
    return control['controls'][pin]['captures']


def world_check(folder, prior, worker, enhanced, expected):
    current = world_record(folder, prior, worker, enhanced)
    for method in ('zero-current', 'zero-center'):
        require(current['results'][method]['sha256'] == expected[method],
                'held scene spatial control changed')
    return current['results']['zero-accum']


def classes(archive, public, state, world=None):
    station = read(public / 'station/report.json')['cases']
    studies = [(ARCHIVE / 'provenance.json', state['station']), (TURBINE, state['engine'])]
    if world:
        studies.append((WORLD, PRIMARY))
        controls = world_spatial(state.get('spatial_control'))
    for source, names in studies:
        proof = read(source)['captures']
        for name in names:
            area = {TURBINE: 'turbine-base', WORLD: 'suite'}.get(
                source, 'station-primary-verified' if name.startswith('station-') else 'station-controls')
            base = archive / area / name
            require(digest(base / 'report.json') == proof[name]['report_sha256'], 'different baseline')
            old = read(base / 'report.json')['results']
            data = {arm: observations(base / f'{tag}.jsonl', old[tag]) for arm, tag in CONTROL.items()}
            if source == WORLD:
                folder = world / name
                world_build = read(folder / 'report.json')['build']['bin_sha256']
                expected = read(WORLD)['builds'][proof[name]['zero']]['bin_sha256']
                require(all(world_build[k] == expected[k] for k in ('render', 'metrics', 'recenter')),
                        'different world renderer or measurements')
                record = world_check(folder, proof[name], state['candidate']['workers']['zero'],
                                     state['post_motion'], proof[name]['results'] if controls is None
                                     else controls[name])
                require('held' in record['settled']['classes'], 'missing held item')
                data['trial'] = observations(folder / 'zero-accum.jsonl', record)
            elif source == TURBINE:
                folder = public / 'engine-trial' / name
                record = read(folder / 'report.json')['results']['zero-accum']
                data['trial'] = observations(folder / 'zero-accum.jsonl', record)
            else:
                record = station[name]['zero-accum']
                if 'statistics' in record:
                    data['trial'] = observations(public / 'station' / f'{name}-zero-accum.jsonl', record)
                else:
                    require(record['archived'] and record['display'] == old['zero-accum']['sha256'],
                            'missing changed score')
                    data['trial'] = data['zero']
            for window, (lo, hi) in PARTS.items():
                denominator = None
                for arm, frames in data.items():
                    scores = summarize(frames[lo:hi])
                    groups = {'all': scores, **scores['classes']}
                    sizes = {k: [r[field] for field in QUALITY[:4]] for k, r in groups.items()}
                    require(denominator is None or sizes == denominator, 'different edge or pair mask')
                    denominator = sizes
                    for label, row in groups.items():
                        yield [name, window, label, arm, *(row[k] for k in QUALITY)]


def world_intervals(rows):
    """Enumerate all 6^6 whole-camera resamples, with each paired path kept intact."""
    for group in ('all', 'held'):
        by_key = {(case, arm): dict(zip(QUALITY, obs, strict=True))
                  for case, window, label, arm, *obs in rows
                  if case in PRIMARY and window == 'settled' and label == group}
        for metric in ('psnr', 'flicker', 'severe_ppm', 'detail', 'lost_fraction', 'matched_luma_rmse'):
            delta = [by_key[case, 'trial'][metric] - by_key[case, 'zero'][metric] for case in PRIMARY]
            leave = [fmean(delta[:i]+delta[i+1:]) for i in range(len(PRIMARY))]
            yield [group, metric, *delta, fmean(delta), *ci6(delta), min(leave), max(leave)]


def overlap(row):
    """Order of the four low bits is trial, DLSS, FSR4-VK and original Zero."""
    votes = [int(row[str(i)]) for i in range(16)]
    require(min(votes) >= 0 and sum(votes) == int(row['n']), 'different overlap denominator')
    arms = [sum(n for i, n in enumerate(votes) if i & b) for b in (1, 2, 4, 8)]
    return [int(row['n']), *arms, votes[1]+votes[9], votes[6]+votes[14], votes[7]+votes[15],
            votes[1], votes[8]]


def tails(folder, suite):
    for scene, shot in suite['shots'].items():
        root = folder / scene
        record = read(root / 'report.json')
        require(record['bits_lsb_first'] == ['trial', 'dlss', 'fsr4', 'zero'] and
                record['trial'] == suite['candidates']['trial'] and
                record['profile'] == shot['report_sha256'] and record['truth'] == shot['truth'] and
                record['votes'] == digest(root / 'votes.csv'), 'different overlap profile')
        with (root / 'votes.csv').open() as table:
            rows = list(csv.DictReader(table))
        require({(r['fit'], r['threshold']) for r in rows if r['group'] == 'all'} ==
                {(m, x) for m in ('raw', 'split', 'exact') for x in ('16', '32')}, 'missing fit')
        for row in rows:
            yield [scene, row['fit'], row['threshold'], row['group'], *overlap(row)]


def write(archive, public, receipt, output, suite, world, votes=None):
    os.umask(0o077)
    verify(public, receipt)
    state = read(public / 'checks.json')
    record = {'receipt': receipt, 'worker': state['candidate']['workers']['zero'],
              'clock': timing(public, state), 'motion': None}
    output.mkdir()
    table = output / 'classes.csv'
    scores = list(classes(archive, public, state, world))
    write_table(table, ['case', 'window', 'class', 'arm', *QUALITY], scores)
    record['classes'] = digest(table)
    if world:
        if state.get('spatial_control'):
            record['world_spatial'] = {'control': state['spatial_control'], 'evidence': WORLD_SPATIAL}
        record['world_reports'] = {k: digest(world / k / 'report.json') for k in PRIMARY}
        paired_table = output / 'world.csv'
        write_table(paired_table, ['class', 'metric', *PRIMARY, 'mean', 'lo', 'hi', 'drop_one_min',
                                   'drop_one_max'], world_intervals(scores))
        record['world'] = digest(paired_table)
    if suite is not None:
        report = read(suite)
        require(report['schema'] == 2 and report['candidates']['trial'] == record['worker'] and
                set(report['shots']) == {'pilot', *state['engine']}, 'different motion cohort')
        for name, shot in report['shots'].items():
            actual = (read(public / 'pilot/split.json')['inputs']['trial']['rgba_sha256']
                      if name == 'pilot' else
                      read(public / 'engine-trial' / name / 'report.json')['results']['zero-accum']['sha256'])
            require(shot['inputs']['trial'] == actual, 'motion replay differs from public trial')
        record['motion'] = {'suite': digest(suite)}
        for field, key in [('rows', 'columns'), ('profiles', 'profile_columns'),
                           ('footprints', 'footprint_columns'), ('edges', 'edge_columns')]:
            path = output / (field + '.csv')
            write_table(path, report[key], report[field])
            record['motion'][field] = digest(path)
        if votes:
            path = output / 'tail.csv'
            write_table(path, ['case', 'fit', 'threshold', 'group', 'pairs', 'trial', 'dlss', 'fsr4',
                               'zero', 'trial_both_below', 'below_both_above', 'all_three',
                               'trial_only', 'zero_only'], tails(votes, report))
            record['motion']['tail'] = digest(path)
            record['motion']['overlap'] = {k: digest(votes / k / 'report.json') for k in report['shots']}
            record['motion']['flow'] = {k: read(votes / k / 'report.json').get('flow') for k in report['shots']}
    path = output / 'bounds.json'
    with path.open('x') as f:
        json.dump(record, f, allow_nan=False, indent=2)
        f.write('\n')
    print('Public sensitivity', digest(path), flush=True)


if __name__ == '__main__':
    parser = ArgumentParser(description=__doc__)
    for name in ('archive', 'public', 'output'):
        parser.add_argument(name, type=Path)
    parser.add_argument('--receipt', required=True, help='verified public comparison SHA-256')
    parser.add_argument('--suite', type=Path, help='motion_suite.py report with both contrast checks')
    parser.add_argument('--world', type=Path, help='paired suite.py reports with the camera-held prop')
    parser.add_argument('--tails', type=Path, help='private vote directories named by scene')
    a = parser.parse_args()
    if a.tails and not a.suite:
        parser.error('--tails requires --suite')
    write(a.archive, a.public, a.receipt, a.output, a.suite, a.world, a.tails)
