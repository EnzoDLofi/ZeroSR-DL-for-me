"""Balanced GPU dispatch runs over an already verified private RGSS take."""
import argparse
import json
import math
import os
import resource
import shutil
import statistics
import sys
import time
from contextlib import nullcontext
from pathlib import Path

from compare import isolated, source_info
from instrument import HERE, digest, require
from isolated import local, plain

sys.path.insert(0, str(HERE.parent))
from clips import library_info, load_build, run_vendor, run_zero
from host_meter import counters, interval

ARMS = ('spatial', 'zero', 'dlss', 'fsr4')
LATE = 8


def order():
    # A four-treatment Williams design balances both position and the
    # immediately preceding treatment within each row.
    return [[ARMS[(slot + r) % 4] for slot in (0, 1, 3, 2)] for r in range(4)]


def validate(arm, baseline, measured, frames):
    def identity(item):
        return {k: v for k, v in item.items() if k not in ('gpu_us', 'confirmed')}

    require(arm in ARMS and identity(measured) == identity(baseline) and
            baseline['confirmed'] and all(h == measured['rgba_sha256'] for h in baseline['confirmed']),
            'worker, trace or output changed for ' + arm)
    if arm in ('dlss', 'fsr4'):
        require(measured['camera'] == 'reversed-finite per-frame' and
                measured['signals'] == 'all reactive 0', 'different vendor signals')
    else:
        require(measured['temporal'] == (arm == 'zero') and not measured['recenter_option'],
                'different Zero mode')
        counts = measured['locked_total']
        expected = int(arm == 'zero')
        require(len(counts) == frames and
                all(counts[t] - counts[t - 1] == expected for t in range(LATE, frames)),
                'late frames outside expected lock')
    values = measured['gpu_us']
    require(len(values) == frames and all(math.isfinite(t) and t > 0 for t in values),
            'invalid GPU timestamps')


def summary(runs, frames):
    require([r['arm'] for r in runs] == [a for row in order() for a in row], 'missing or reordered trial')
    result = {}
    for arm in ARMS:
        rows = [r['gpu_us'] for r in runs if r['arm'] == arm]
        require(frames >= LATE + 4 and all(len(row) == frames for row in rows), 'short measurement')
        samples = sorted(t for row in rows for t in row[LATE:])
        require(all(math.isfinite(t) and t > 0 for t in samples), 'bad sample')
        result[arm] = {'n': len(samples), 'median': statistics.median(samples),
                       'p95_nearest_rank': samples[math.ceil(.95*len(samples))-1], 'max': samples[-1],
                       'round_medians': [statistics.median(r[LATE:]) for r in rows]}
    return result


def check(a):
    take, clip = source_info(a.source)
    proof = json.loads(plain(a.receipt).read_text())
    original = plain(a.reference / 'report.json')
    data = json.loads(original.read_text())
    require(clip.frames >= LATE + 4 and clip.pattern == proof['pattern'] == data['label'] == 'rgss' and
            data['complete'] and data['repeats'] >= 2 and data['truth'] is None and
            data['clip'] == json.loads(json.dumps(vars(clip))) and
            proof['active_runtime'] and proof['graceful'] and proof['read_only'] and proof['loopback_only'] and
            digest(plain(a.source / 'take.json')) == data['source'] == proof['take_sha256'] and
            proof['report_sha256'] == digest(original) and data['build'] == load_build(a.bin),
            'pilot, reference or workers changed')
    for arm in ARMS:
        ref = data['arms'][arm]
        require(ref['rgba_sha256'] == proof['output'][arm] and
                data['build']['bin_sha256']['zero' if arm == 'spatial' else arm] ==
                proof['workers']['zero' if arm == 'spatial' else arm], 'unmatched baseline')
        validate(arm, ref, ref, clip.frames)
        if arm in ('dlss', 'fsr4'):
            require(ref['library'] == library_info(arm, plain(getattr(a, arm))) and
                    ref['library']['binary_sha256'] == proof['runtime_sha256'][arm] and
                    take['gpu'] in ref['gpu'], 'unmatched provider')
    return take, clip, data, digest(a.receipt)


def audit(root, record):
    """Verify the retained measurements without running or querying the GPU."""
    report = json.loads(plain(record).read_text())
    runs = report['trials']
    require(report['complete'] and report['schema'] == 1 and not report['attributed'] and
            report['order'] == order() and report['late_start'] == LATE and
            report['dispatch_us'] == summary(runs, report['frames']), 'invalid dispatch summary')
    for i, trial in enumerate(runs):
        name = trial['arm']
        path = plain(root / f'{i//4}-{name}' / 'stdout.txt')
        require(digest(path) == trial['trace_sha256'], 'changed worker trace')
        rows = [row.split() for row in path.read_text().splitlines()]
        values = ([float(row[4]) for row in rows] if name in ('spatial', 'zero')
                  else [float(row[2]) for row in rows if row and row[0] == 'frame'])
        require(values == trial['gpu_us'] and sum(values)*1000 < trial['worker_validation_ns'],
                'changed timing samples')
    if report['shared'] is not None:
        endpoints = plain(root / 'endpoints.json')
        require(digest(endpoints) == report['shared']['endpoints_sha256'], 'different meter record')
        raw = json.loads(endpoints.read_text())
        require(len(raw['trials']) == len(runs), 'missing counter intervals')
        for span in [raw['all'], *raw['trials']]:
            require(interval(span['before'], span['after']) == span, 'counter readback changed')
        require(all(v == report['shared'][k] for k, v in raw['all'].items()
                    if k not in ('before', 'after')), 'changed shared energy')


def run(a):
    require(int(os.getenv('THOR_JOBS', '0')) >= 1, 'run under host_slots.py')
    os.sched_setaffinity(0, sorted(os.sched_getaffinity(0))[-1:])
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    os.umask(0o077)
    for path in (a.source, a.reference, a.receipt, a.bin, a.dlss, a.fsr4, a.output.parent):
        local(path)
        require(path.resolve() == path and (path == a.output.parent or not a.output.is_relative_to(path)),
                'use separate absolute paths')
    require(a.output.parent.stat().st_uid == os.getuid() and not a.output.parent.stat().st_mode & 0o077,
            'use an owner-only output directory')
    take, clip, reference, receipt_hash = check(a)
    require(shutil.disk_usage(a.output.parent).free > (5 << 30) + 4*clip.ow*clip.oh*clip.frames, 'disk space')
    a.output.mkdir()
    measurements, readings = [], []
    energy = None
    with (counters(a.energy_index) if a.energy_index is not None else nullcontext()) as read:
        if read:
            start = read()
            require(start['nvml_devices'] == 1 and start['gpu_name'] == take['gpu'],
                    'cannot bind energy to one GPU')
        for number, row in enumerate(order()):
            for arm in row:
                output = a.output / f'{number}-{arm}'
                if read:
                    before = read()
                t0 = time.monotonic_ns()
                if arm in ('spatial', 'zero'):
                    item = run_zero(a.bin, clip, a.source, output, arm == 'zero', execute=isolated)
                else:
                    item = run_vendor(a.bin, arm, getattr(a, arm), clip, a.source, output, execute=isolated)
                wall = time.monotonic_ns() - t0
                if read:
                    readings.append(interval(before, read()))
                validate(arm, reference['arms'][arm], item, clip.frames)
                rendered = plain(output / 'out.rgba')
                require(rendered.stat().st_nlink == 1 and digest(rendered) == item['rgba_sha256'],
                        'changed worker output')
                rendered.unlink()  # Fresh duplicate only, retain the baseline and all logs.
                measurements.append({'arm': arm, 'gpu_us': item['gpu_us'], 'worker_validation_ns': wall,
                                     'rgba_sha256': item['rgba_sha256'],
                                     'trace_sha256': digest(plain(output / 'stdout.txt'))})
                print(number + 1, arm, item['rgba_sha256'][:12], flush=True)
        if read:
            energy = interval(start, read())
    require(check(a) == (take, clip, reference, receipt_hash), 'input or workers changed')
    if energy is not None:
        raw = a.output / 'endpoints.json'
        with raw.open('x') as stream:
            json.dump({'all': energy, 'trials': readings}, stream, allow_nan=False)
        samples = [m[k] for m in readings for k in ('before', 'after')]
        energy = {k: v for k, v in energy.items() if k not in ('before', 'after')}
        energy.update({k: start[k] for k in ('gpu_name', 'nvml_devices', 'driver')})
        energy.update(endpoints_sha256=digest(raw), samples=len(samples))
        for key in ('graphics_mhz', 'gpu_utilization_pct'):
            values = [m[key] for m in samples]
            energy[key] = [min(values), max(values)]
        for key in ('graphics_clients', 'compute_clients'):
            energy[key] = [sum(m[key] is True for m in samples), sum(m[key] is None for m in samples)]
    report = {'schema': 1, 'complete': True, 'attributed': False, 'receipt_sha256': receipt_hash,
              'frames': clip.frames, 'late_start': LATE, 'order': order(), 'trials': measurements,
              'dispatch_us': summary(measurements, clip.frames), 'shared': energy}
    target = a.output / 'timing.json'
    with target.open('x') as out:
        json.dump(report, out, indent=2, sort_keys=True, allow_nan=False)
        out.write('\n')
    audit(a.output, target)
    print('PASS verified dispatch timing', digest(target))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for field in ('source', 'reference', 'receipt', 'bin', 'dlss', 'fsr4', 'output'):
        parser.add_argument(field, type=Path)
    parser.add_argument('--energy-index', type=int, help='optional read-only shared NVML and RAPL counters')
    args = parser.parse_args()
    for key, value in vars(args).items():
        if isinstance(value, Path):
            setattr(args, key, Path(os.path.abspath(value)))
    run(args)
