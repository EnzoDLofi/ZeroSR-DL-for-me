#!/usr/bin/env python3
"""One public candidate run. All tasks are local and the only game packet is the pilot."""
from argparse import ArgumentParser
import csv
import json
import os
from pathlib import Path
import subprocess
import sys

from build import HERE, digest
from clips import load_build, require
from paired_meter import ORDER, audit as audit_meter
from path_check import ARCHIVE, CORE, same_result, verify_sources
from post_mode import usage
from run import save
from transition_summary import CASES, audit

TURBINE = HERE / 'evidence/turbine/provenance.json'
GRADIENT = HERE / 'evidence/gradient-control.json'
GRADIENT_PIN = 'e82ad66455bfaf18374135a4f8f1b8f40e0e8ced272cdd4a71ea984449322aad'
PRECISION = HERE / 'evidence/precision-control.json'
PRECISION_PIN = 'bd93d7d586cca2747a9e094d156fa9b0956215faa220fa40cb0f0fbb6b72ac03'
PILOT = '9afba27bda0e495471b5844bf5c7f0f7a30ac2dff2fb82bbdbc19a957f86df8e'


def read(path):
    return json.loads(path.read_text())


def identity(folder, against, enhanced, expected=None):
    config = load_build(folder)
    verify_sources(config, against)
    need = {'zero', 'zero-drs', 'phase', 'station', 'station-ev', 'metrics', 'recenter'}
    require(need <= set(config['bin_sha256']), 'missing comparison workers')
    if expected:
        require(config['bin_sha256']['zero'] == expected, 'unexpected trial executable')
    return {'build': digest(folder / 'build.json'), 'post_motion': enhanced,
            'workers': {k: config['bin_sha256'][k] for k in sorted(need)}}


def spatial_controls(pin):
    if pin is None:
        return None
    path = {GRADIENT_PIN: GRADIENT, PRECISION_PIN: PRECISION}.get(pin)
    require(path and pin == digest(path), 'different spatial control')
    control = read(path)
    require(control['station'] == digest(ARCHIVE / 'provenance.json') and
            control['turbine'] == digest(TURBINE), 'spatial control used a different reference')
    return control['captures']


def check_spatial(controls, name, key, image, archive):
    expected = controls[name][key]['display'] if controls is not None else archive['results'][key]
    require(image == expected, f'non-temporal output changed for {name} {key}')


def path_gate(folder, expected, names, pin=None):
    controls = spatial_controls(pin)
    report = read(folder / 'report.json')
    require(report['complete'] and report['table'] == digest(folder / 'quality.csv') and
            report['station'] == digest(ARCHIVE / 'provenance.json') and
            set(report['cases']) == set(names), 'incomplete station evidence')
    archive = read(ARCHIVE / 'provenance.json')['captures']
    observations = {}
    for name, arms in report['cases'].items():
        require(set(arms) == {'zero-accum', 'zero-center', 'zero-current'}, 'missing static arm')
        for key, arm in arms.items():
            if key != 'zero-current':
                same_result(arm['fixed'], arm['indexed'])
            if key != 'zero-accum':
                check_spatial(controls, name, key, arm['display'], archive[name])
            require((key == 'zero-accum' and expected) == ('post_motion_sources' in arm),
                    'wrong enhanced mode')
        acc = arms['zero-accum']
        observations[name] = {'frames': len(acc['fixed']['locked_total']),
                              'locked': acc['fixed']['locked_total'][-1],
                              'enhanced': acc.get('post_motion_sources')}
    if expected:
        require(any(r['enhanced'] for r in observations.values()), 'no enhanced station output')
    return observations


def engine_gate(folder, build, enabled, pin=None):
    controls = spatial_controls(pin)
    results = {}
    for name, old in read(TURBINE)['captures'].items():
        root = folder / name
        current = read(root / 'report.json')
        require(current['complete'] and current['build'] == build and
                current['previous_report_sha256'] == old['report_sha256'] and
                all(current[k] == old[k] for k in ('engine', 'reference', 'settings')) and
                all(current['sources'][k] == old['sources'][k] for k in ('off', 'rgss')),
                'unmatched engine evidence')
        for arm in ('zero-center', 'zero-current', 'zero-accum'):
            count = usage(root / (arm + '-stderr.txt'), enabled, 24, temporal=arm == 'zero-accum')
            if arm != 'zero-accum':
                check_spatial(controls, name, arm, current['results'][arm]['sha256'], old)
        result = current['results']['zero-accum']
        results[name] = {'enhanced': count, 'locked': result['segments'][0]['locked_total'][-1],
                         'report': digest(root / 'report.json')}
    return results


def pilot_gate(path, worker, enabled):
    trial = path / 'trial'
    report, scores = read(trial / 'report.json'), read(path / 'split.json')
    require(report['binary_sha256'] == digest(worker) and report['truth'] is None,
            'different game trial')
    results = {}
    for label, table in (('vendor', scores), ('all', scores['minimum'])):
        source = path if label == 'vendor' else path / 'minimum'
        entry = table['inputs']['trial']
        require(table['truth'] is None and table['receipt_sha256'] == PILOT and
                table['trace_sha256'] == digest(source / 'split.txt') and
                entry['report_sha256'] == digest(trial / 'report.json') and
                entry['binary_sha256'] == report['binary_sha256'] and
                entry['rgba_sha256'] == report['candidate']['rgba_sha256'],
                'different split evidence')
        results[label] = {k: {'raw': v['raw']['late'],
                              'matched': v['split']['late'] if v['split']['matched'] else None}
                          for k, v in table['arms'].items()}
    return {'truth': None, 'split': digest(path / 'split.json'),
            'enhanced': usage(trial / 'zero/stderr.txt', enabled, 24),
            'locked': report['candidate']['locked_total'][-1], 'residuals': results}


def transition_gate(path, build, enabled):
    observations = {}
    for name in CASES:
        root = path / name
        run = read(root / 'report.json')
        require(run['complete'] and run['build'] == build, 'wrong transition worker')
        for arm, item in run['arms'].items():
            trace = item['trace']
            temporal = arm.endswith('-rgss')
            require(temporal == trace['temporal'], 'wrong motion mode')
            n = len(trace['locked_total'])
            observations[name + '/' + arm] = {
                'frames': n, 'locked': trace['locked_total'][-1],
                'enhanced': usage(root / (arm + '-stderr.txt'), enabled, n, temporal=temporal)}
    return observations


def rows(path):
    with path.open(newline='') as stream:
        return list(csv.DictReader(stream))


def comparisons(output, pin=None):
    # Record strict observations, without tolerance fitting or pooling
    # different scenes. Report regressions separately for every method.
    quality = {}
    # The newest baseline checks the release nearest to the trial. Keep
    # older deltas available without altering earlier receipt formats.
    controls = {}
    if pin is not None:
        controls['gradient'] = spatial_controls(GRADIENT_PIN)
        if pin != GRADIENT_PIN:
            controls['precision'] = spatial_controls(pin)
    for suite, source, trial in (
            ('station', ARCHIVE / 'quality.csv', output / 'station/quality.csv'),
            ('cycles', TURBINE.parent / 'quality.csv', output / 'engine/quality.csv')):
        previous = {(v['case'], v['arm']): v for v in rows(source)}
        for result in rows(trial):
            if suite == 'station' and result['arm'] != 'zero-accum':
                continue
            if suite == 'cycles' and (result['controller'] != 'trial' or result['window'] != 'settled'):
                continue
            name = result['case']
            arms = ('zero-accum', 'zero-center', 'zero-current', 'dlss-rgss', 'fsr4-rgss')
            quality[name] = {arm: difference(result, previous[name, arm]) for arm in arms}
            for kind, baseline in controls.items():
                for arm, entry in baseline[name].items():
                    quality[name][kind + '-' + arm] = difference(result, entry['quality'])
    require(set(quality) == set(read(output / 'station/report.json')['cases']) |
            set(read(TURBINE)['captures']), 'missing quality comparisons')
    all_windows = rows(output / 'paired/quality.csv')
    index = {(r['case'], r['arm'], r['window']): r for r in all_windows}
    for (case, name, window), result in index.items():
        if '-candidate-rgss' not in name or window not in ('0-47', '0-23', '12-23'):
            continue
        controls = ('zero-rgss', 'zero-off', 'dlss-rgss', 'fsr4-rgss')
        prefix = name.split('-')[0]
        quality[f'{case}/{prefix}/{window}'] = {
            arm: difference(result, index[case, prefix + '-' + arm, window]) for arm in controls}
    return quality


def difference(trial, previous):
    signs = {'psnr': 1, 'flicker': -1, 'severe_ppm': -1, 'matched_luma_rmse': -1,
             'matched_hf_rmse': -1, 'lost_fraction': -1}
    values = {k: float(trial[k])-float(previous[k]) for k in signs
              if trial.get(k) not in (None, '') and previous.get(k) not in (None, '')}
    require({'psnr', 'severe_ppm', 'flicker'} <= values.keys(), 'missing primary quality measurements')
    return {'delta': values, 'worse': [k for k, x in values.items() if signs[k]*x < 0]}


def timed_gate(a, output, trial, state):
    audit_meter(output / 'timing')
    timing = read(output / 'timing/timing.json')
    require(timing['workers']['trial'] == digest(trial / 'zero'), 'different timed trial')
    for i, row in enumerate(ORDER):
        k = row.index('trial')
        require(usage(output / f'timing/{i}-trial/stderr.txt', a.post_motion, 24) ==
                state['station']['station-pan']['enhanced'] and
                timing['runs'][i*4+k]['rgba'] == timing['images']['trial'], 'different timed trial')
    return {'dispatch_us': timing['dispatch_us'], 'shared': timing['shared'],
            'attributed': False, 'drift': [r for r in timing['runs'] if 'drift' in r]}


def qualify(a):
    require(int(os.getenv('THOR_JOBS', '0')) >= 1, 'launch through host_slots.py')
    os.umask(0o077)
    base = load_build(a.control)
    source = read(ARCHIVE / 'provenance.json')['captures']
    require(base['bin_sha256']['zero'] == source['station-pan']['zero'], 'wrong historical Zero')
    original = read(HERE / 'evidence/transitions/provenance.json')
    for case in CASES:
        data, sha = audit(case, a.transitions / case)
        require(original['reports'][case] == sha and data['build'] == base, 'different baseline')
    game = a.archive / 'longshot'
    receipt = game / 'pilot-witness.json'
    require(digest(receipt) == PILOT, 'different development pilot')
    output = a.output.resolve()
    output.mkdir(mode=0o700)
    summary = output / 'checks.json'
    state = {'complete': False, 'pilot_receipt': PILOT, 'post_motion': a.post_motion,
             'baseline': digest(a.control / 'build.json'), 'stages': {}}
    pin = PRECISION_PIN if a.precision_control else GRADIENT_PIN if a.gradient_control else None
    if pin:
        spatial_controls(pin)
        state['spatial_control'] = pin
    mode = ['--post-motion'] if a.post_motion else []

    def execute(name, tool, *args, enhanced=False):
        state['stage'] = name
        save(summary, state)
        log = output / (name + '.log')
        print('Starting', name, flush=True)
        cmd = [sys.executable, '-B', HERE / tool, *args]
        with log.open('xb') as stream:
            status = subprocess.run(cmd, env=dict(os.environ, ZERO_POST_MOTION=str(int(enhanced))),
                                    stdout=stream, stderr=subprocess.STDOUT)
        require(status.returncode == 0, f'{name} failed, see {log}')
        state['stages'][name] = digest(log)
        save(summary, state)

    trial = a.bin or output / 'worker'
    if a.sr_source:
        execute('build', 'build.py', trial, '--chain', a.chain, '--sr-source', a.sr_source,
                '--station', '--transitions', '--phase', enhanced=a.post_motion)
    state['candidate'] = identity(trial, base, a.post_motion, a.expect)
    build = load_build(trial)
    # The archived camera is independent from the private game packet.
    execute('station', 'path_check.py', trial, output / 'station', *mode, *(['--all'] if a.all else []))
    state['station'] = path_gate(output / 'station', a.post_motion, source if a.all else CORE, pin)
    execute('pilot', 'longshot/split.py', game / 'pilot', game / 'replay-pilot', receipt,
            output / 'pilot', '--all', '--minimum', '--binary', 'trial', trial / 'zero')
    state['pilot'] = pilot_gate(output / 'pilot', trial / 'zero', a.post_motion)
    for name, worker in (('engine-control', a.control), ('engine-trial', trial)):
        execute(name, 'cycles_capture.py', 'run', worker, a.archive / 'cycles-v2', output / name,
                '--previous', TURBINE, '--phase-bin', trial, '--phase-matched')
    execute('engine', 'controllers.py', TURBINE, output / 'engine', output / 'engine-control',
            'trial=' + str(output / 'engine-trial'))
    state['engine'] = engine_gate(output / 'engine-trial', build, a.post_motion, pin)
    reruns = output / 'transitions'
    reruns.mkdir()
    for name in CASES:
        execute(name, 'transitions.py', trial, name, reruns / name, '--source-temp', output,
                '--previous', a.transitions / name / 'report.json')
    execute('paired', 'transition_summary.py', a.transitions, output / 'paired', '--candidate', reruns)
    state['transitions'] = transition_gate(reruns, build, a.post_motion)
    execute('probes', 'preview.py', trial, output / 'probes', '--reference-temp', output,
            *mode, '--all' if a.all else '--probes')
    diagnostic = read(output / 'probes/report.json')
    require(diagnostic['complete'] and diagnostic['build'] == build, 'different preview study')
    state['probes'] = {name: {key: {'locked': row['arms']['off']['locked_total'][-1],
                                   'enhanced': row['arms']['off'].get('post_motion_sources')}
                             for key, row in variants.items()}
                       for name, variants in diagnostic['cases'].items()}
    if a.no_timing:
        state['timing_omitted'] = True
        state['timing'] = None
    else:
        execute('timing', 'paired_meter.py', a.control, trial, output / 'station/report.json',
                output / 'timing', '--dlss', a.dlss, '--fsr4', a.fsr4, '--energy-index', '0',
                '--measure-drift', a.archive / 'station-redraw/station-pan', *mode)
        state['timing'] = timed_gate(a, output, trial, state)
    state['quality'] = comparisons(output, pin)
    require(state['candidate'] == identity(trial, base, a.post_motion, a.expect) and
            digest(receipt) == PILOT and load_build(a.control) == base, 'original or trial changed')
    state['stage'] = 'complete'
    state['complete'] = True
    save(summary, state)
    print('Verified public reports', digest(summary), flush=True)
    subprocess.run([sys.executable, '-B', HERE / 'qualification_report.py', output], check=True)


if __name__ == '__main__':
    parser = ArgumentParser(description=__doc__)
    for key in ('archive', 'control', 'transitions', 'output'):
        parser.add_argument(key, type=Path)
    for key in ('dlss', 'fsr4'):
        parser.add_argument('--' + key, type=Path)
    parser.add_argument('--no-timing', action='store_true',
                        help='use archived vendors without launching a balanced repeat or collecting power')
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument('--bin', type=Path)
    source.add_argument('--sr-source', type=Path)
    parser.add_argument('--chain', type=Path)
    parser.add_argument('--post-motion', action='store_true')
    parser.add_argument('--expect', help='expected SHA-256 of fixed trial')
    parser.add_argument('--all', action='store_true', help='also run every station and startup control')
    spatial = parser.add_mutually_exclusive_group()
    spatial.add_argument('--gradient-control', action='store_true',
                         help='Require the exact 8018a907 spatial outputs and compare against both baselines')
    spatial.add_argument('--precision-control', action='store_true',
                         help='Require the exact 6a5cd434 spatial outputs and retain both earlier comparisons')
    opts = parser.parse_args()
    if bool(opts.chain) != bool(opts.sr_source):
        parser.error('--chain and --sr-source go together')
    if not opts.no_timing and not (opts.dlss and opts.fsr4):
        parser.error('supply --dlss and --fsr4 for timing, or use --no-timing')
    for name, value in vars(opts).items():
        if isinstance(value, Path):
            setattr(opts, name, value.resolve())
    qualify(opts)
