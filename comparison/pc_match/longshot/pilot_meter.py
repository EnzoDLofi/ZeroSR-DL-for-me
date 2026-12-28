"""Time the qualified public pilot against matched post-off or historical Zero and two providers."""
from argparse import ArgumentParser
import json
import os
from pathlib import Path
import resource
import time
from types import SimpleNamespace

import delivery
from compare import isolated, source_info
from holdout import owner
from instrument import HERE, digest, require
from isolated import local, plain
from timing import validate

from clips import library_info, load_build, run_vendor, run_zero
from host_meter import counters, interval
from paired_meter import ARMS, ORDER, audit as audit_meter, shared, summarize
from path_check import COMPARE, same_result
from repeat import compare
from run import save
from temporal_bounds import timing


def baseline_type(base, trial, original, enabled):
    if base['bin_sha256']['zero'] == original:
        return 'archived'
    require(enabled and base['bin_sha256']['zero'] != trial['bin_sha256']['zero'],
            'need an enhanced trial and distinct off worker')
    for k in ('compiler', 'source_sha256', 'sdk_sha256', 'build_script', 'zero_options'):
        require(base[k] == trial[k], 'different disabled source or compiler')
    require(all(trial['bin_sha256'][k] == base['bin_sha256'][k]
                for k in trial['bin_sha256'] if k not in ('zero', 'zero-drs')), 'mixed builds')
    return 'disabled'


def check(a):
    for p in (a.archive, a.public, a.baseline, a.trial, a.bin, a.dlss, a.fsr4):
        local(p)
        require(p.resolve() == p, 'use direct absolute inputs')
    args = SimpleNamespace(candidate=[('trial', a.trial / 'zero', a.public, a.receipt)], archive=a.archive)
    candidate = delivery.nominate(args)['candidates']['trial']
    take, clip = source_info(a.archive / 'pilot')
    witness = delivery.read(a.archive / 'pilot-witness.json')
    reference = delivery.read(a.archive / 'replay-pilot/report.json')
    require(digest(plain(a.archive / 'pilot/take.json')) == reference['source'] == witness['take_sha256']
            and clip.frames == 24 and clip.pattern == 'rgss', 'different pilot input')
    base, trial, providers = [load_build(p) for p in (a.baseline, a.trial, a.bin)]
    require(trial == delivery.read(a.public / 'station/report.json')['build'], 'different public build')
    kind = baseline_type(base, trial, witness['workers']['zero'], candidate['post_motion'])
    expected = {'trial': delivery.read(a.public / 'pilot/trial/report.json')['candidate']}
    if kind == 'archived':
        expected['baseline'] = reference['arms']['zero']
        validate('zero', expected['baseline'], expected['baseline'], clip.frames)
    workers = {'zero': base['bin_sha256']['zero'], 'trial': trial['bin_sha256']['zero']}
    pinned = json.loads((HERE.parent / 'evidence/transitions/provenance.json').read_text())['build']
    for arm in ARMS[2:]:
        ref = expected[arm] = reference['arms'][arm]
        validate(arm, ref, ref, clip.frames)
        workers[arm] = providers['bin_sha256'][arm]
        require(workers[arm] == pinned[arm] and take['gpu'] in ref['gpu'] and
                ref['library'] == library_info(arm, plain(getattr(a, arm))) and
                ref['library']['binary_sha256'] == witness['runtime_sha256'][arm] and
                digest(plain(a.archive / f'replay-pilot/{arm}/out.rgba')) == ref['rgba_sha256'],
                'different provider, worker or image')
    proof = {'pilot': delivery.pins()['pilot'], 'candidate': candidate, 'baseline': kind,
             'workers': workers, 'runtime': witness['runtime_sha256'], 'gpu': take['gpu'],
             'builds': {k: digest(plain(p / 'build.json')) for k, p in
                        (('trial', a.trial), ('baseline', a.baseline), ('vendor', a.bin))},
             'scripts': {n: digest(HERE / n) for n in
                         ('pilot_meter.py', 'timing.py', 'compare.py', 'delivery.py', '../clips.py',
                          '../paired_meter.py', '../host_meter.py', '../temporal_bounds.py')}}
    return clip, expected, proof


def replay(a, clip, expected, proof, arm, output):
    stamps = []

    def execute(path, command):
        stamps.append(time.monotonic_ns())
        result = isolated(path, command)
        stamps.append(time.monotonic_ns())
        return result

    if arm in ARMS[:2]:
        item = run_zero(getattr(a, arm), clip, a.archive / 'pilot', output, True, execute=execute)
        if arm not in expected:
            require(arm == 'baseline' and proof['baseline'] == 'disabled', 'unknown reference')
            expected[arm] = item
        same_result(item, expected[arm])
        enabled = arm == 'trial' and proof['candidate']['post_motion']
        observed = delivery.delivery(output, item, enabled)
        if arm == 'trial':
            require(observed['enhanced'] == proof['candidate']['pilot']['enhanced'],
                    'different trial delivery')
    else:
        item = run_vendor(a.bin, arm, getattr(a, arm), clip, a.archive / 'pilot', output, execute=execute)
        if item['rgba_sha256'] != expected[arm]['rgba_sha256']:
            ref = plain(a.archive / f'replay-pilot/{arm}/out.rgba')
            diff = compare(ref, plain(output / 'out.rgba'), clip)
            save(output / 'drift.json', {'changes': diff, 'reference': digest(ref),
                                         'observed': item['rgba_sha256']})
        validate(arm, expected[arm], item, clip.frames)
    start, end = stamps
    result = {'arm': arm, 'gpu_us': item['gpu_us'], 'rgba': item['rgba_sha256'],
              'elapsed_ns': end-start, 'begin_ns': start, 'end_ns': end,
              'stdout': digest(plain(output / 'stdout.txt')), 'stderr': digest(plain(output / 'stderr.txt'))}
    return result


def span_check(row, span):
    before = span['before']
    after = span['after']
    require(before['time_ns'] <= row['begin_ns'] < row['end_ns'] <= after['time_ns'] and
            row['elapsed_ns'] == row['end_ns'] - row['begin_ns'] and
            0 < sum(row['gpu_us'])*1000 < row['elapsed_ns'], 'inconsistent worker clock')


def results(root):
    folder = root / 'timing'
    audit_meter(folder)
    data = delivery.read(folder / 'timing.json')
    evidence = data['preflight']
    require(data['workers'] == evidence['workers'] and data['order'] == ORDER and
            [r['arm'] for r in data['warmup']] == list(ARMS), 'different timing protocol')
    spans = delivery.read(folder / 'endpoints.json')
    for part in [spans['all'], *spans['trials']]:
        for endpoint in (part['before'], part['after']):
            require(endpoint['gpu_name'] == evidence['gpu'] and endpoint['nvml_devices'] == 1
                    and endpoint['driver'] == data['shared']['driver'], 'changed meter device')
    traces = {}
    observations = data['warmup'] + data['runs']
    for i, row in enumerate(observations):
        arm = row['arm']
        number = 'warm' if i < 4 else str(i//4-1)
        path = folder / f'{number}-{arm}'
        require(row['rgba'] == data['images'][arm] and all(row[k] == digest(plain(path / (k + '.txt')))
                for k in ('stdout', 'stderr')), 'different worker or logs')
        if arm in ARMS[:2]:
            feature = evidence['candidate']
            seen = delivery.delivery(path, data['control'][arm], arm == 'trial' and feature['post_motion'])
            if arm == 'trial':
                require(seen['enhanced'] == feature['pilot']['enhanced'], 'different enhanced count')
            traces[arm] = {k: seen[k] for k in ('locked', 'enhanced')}
        if i >= 4:
            span_check(row, spans['trials'][i-4])
    work_ns = sum(sum(r['gpu_us'])*1000 for r in data['runs'])
    worker_ns = sum(r['elapsed_ns'] for r in data['runs'])
    return {'timing': digest(folder / 'timing.json'), 'candidate': evidence['candidate'],
            'controls': traces, 'baseline': evidence['baseline'],
            'ratios': timing(root, {'timing': data}), 'dispatch_us': data['dispatch_us'],
            'measured_dispatch_seconds': work_ns / 1e9, 'isolated_process_seconds': worker_ns / 1e9,
            'shared': data['shared'], 'attributed': False}


def run(a):
    owner(a.output.parent)
    require(all(not a.output.is_relative_to(p) for p in (a.archive, a.public, a.bin, a.trial, a.baseline)),
            'save the run outside inputs')
    clip, expected, proof = check(a)
    a.output.mkdir(mode=0o700)
    folder = a.output / 'timing'
    folder.mkdir()
    for_warmup = []
    for arm in ARMS:
        path = folder / ('warm-' + arm)
        for_warmup.append(replay(a, clip, expected, proof, arm, path))
        plain(path / 'out.rgba').unlink()
    rows, spans = [], []
    with counters(0) as read:
        opened = read()
        require(opened['nvml_devices'] == 1 and opened['gpu_name'] == proof['gpu'], 'wrong GPU')
        for i, order in enumerate(ORDER):
            for arm in order:
                path = folder / f'{i}-{arm}'
                start = read()
                row = replay(a, clip, expected, proof, arm, path)
                spans.append(interval(start, read()))
                span_check(row, spans[-1])
                rows.append(row)
                plain(path / 'out.rgba').unlink()
                print(i, arm, row['rgba'][:12], flush=True)
        raw = {'all': interval(opened, read()), 'trials': spans}
    require(check(a)[2] == proof, 'changed pilot or worker')
    save(folder / 'endpoints.json', raw)
    save(folder / 'timing.json', {'complete': True, 'attributed': False, 'order': ORDER,
         'preflight': proof, 'warmup': for_warmup, 'workers': proof['workers'], 'measure_drift': False,
         'control': {name: {k: expected[name][k] for k in COMPARE} for name in ARMS[:2]},
         'images': {k: v['rgba_sha256'] for k, v in expected.items()}, 'runs': rows,
         'dispatch_us': summarize(rows), 'shared': shared(raw), 'endpoints': digest(folder / 'endpoints.json')})
    index = a.output / 'index.json'
    save(index, results(a.output))
    print('Verified pilot dispatch timing', digest(index))


if __name__ == '__main__':
    parser = ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest='mode', required=True)
    for key in ('check', 'run'):
        stage = modes.add_parser(key)
        for name in ('archive', 'public', 'trial', 'baseline', 'bin', 'dlss', 'fsr4'):
            stage.add_argument(name, type=Path)
        if key == 'run':
            stage.add_argument('output', type=Path)
        stage.add_argument('--receipt', required=True)
    verify = modes.add_parser('verify')
    verify.add_argument('output', type=Path)
    verify.add_argument('--index', required=True)
    args = parser.parse_args()
    os.umask(0o077)
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    require(int(os.environ.get('THOR_JOBS', 0)) > 0, 'use host_slots.py')
    os.sched_setaffinity(0, sorted(os.sched_getaffinity(0))[-1:])
    if args.mode == 'check':
        record = check(args)[2]
        print('CPU preflight', record['baseline'], record['workers'])
    elif args.mode == 'verify':
        owner(args.output)
        manifest = plain(args.output / 'index.json')
        require(digest(manifest) == args.index and delivery.read(manifest) == results(args.output),
                'different pilot timing')
        print('Verified pilot dispatch timing', args.index)
    else:
        run(args)
