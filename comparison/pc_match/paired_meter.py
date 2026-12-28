#!/usr/bin/env python3
"""Counterbalance fixed and candidate ZeroSR against pinned station-pan vendor replays."""
from argparse import ArgumentParser
from contextlib import nullcontext
import json
import math
import os
from pathlib import Path
import shutil
from statistics import median
import tempfile
import time
from types import SimpleNamespace

from build import HERE, digest
from clips import load_build, require, run_vendor, run_zero
from host_meter import counters, interval
from path_check import ARCHIVE, same_result
from post_mode import usage
from repeat import compare
from run import render, save, timeline

ARMS = ('baseline', 'trial', 'dlss', 'fsr4')
ORDER = [[ARMS[(offset + r) % 4] for offset in (0, 1, 3, 2)] for r in range(4)]
WINDOWS = {'probe': (0, 7), 'late': (12, 24)}


def summarize(runs):
    require([r['arm'] for r in runs] == sum(ORDER, []), 'missing or reordered run')
    require(all(len(r['gpu_us']) == 24 and all(math.isfinite(t) and t > 0 for t in r['gpu_us'])
                for r in runs), 'bad GPU timestamps')
    result = {}
    for arm in ARMS:
        key = {}
        selected = [r for r in runs if r['arm'] == arm]
        if arm in ARMS[:2]:
            require(len({r['rgba'] for r in selected}) == 1, 'different Zero images')
        for window, (a, b) in WINDOWS.items():
            rows = [r['gpu_us'][a:b] for r in selected]
            values = sorted(sum(rows, []))
            key[window] = dict(n=len(values), median=median(values), max=values[-1],
                               p95=values[math.ceil(.95*len(values))-1],
                               round_medians=[median(row) for row in rows])
        result[arm] = key
    return result


def validate_drift(row, images, measured):
    arm = row['arm']
    if row['rgba'] == images[arm]:
        require('drift' not in row, 'unexpected drift report')
        return
    require(measured and arm in ARMS[2:] and 'drift' in row, 'unmeasured or non-vendor drift')
    pixels, changed, alpha, mae, peak, severe = row['drift']
    require(pixels == 1920 * 1080 * 24 and 0 <= severe <= changed <= pixels
            and 0 <= alpha <= pixels and changed + alpha > 0 and 0 <= mae <= peak <= 255
            and (changed > 0) == (mae > 0) and (peak >= 64) == (severe > 0),
            'invalid pixel drift measurement')


def shared(raw):
    spans = raw['trials']
    require(len(spans) == 16, 'missing meter readings')
    for row in [raw['all'], *spans]:
        require(row == interval(row['before'], row['after']), 'different power counters')
    endpoints = [r[k] for r in spans for k in ('before', 'after')]
    first = raw['all']['before']
    stamps = [first['time_ns'], *(r['time_ns'] for r in endpoints), raw['all']['after']['time_ns']]
    require(all(i < j for i, j in zip(stamps, stamps[1:])), 'out-of-order counters')
    totals = {k: v for k, v in raw['all'].items() if k not in ('before', 'after')}
    totals.update({k: first[k] for k in ('gpu_name', 'driver', 'nvml_devices')})
    for k in ('graphics_mhz', 'gpu_utilization_pct'):
        obs = [r[k] for r in endpoints]
        totals[k] = [min(obs), max(obs)]
    for k in ('graphics_clients', 'compute_clients'):
        totals[k] = [sum(r[k] is v for r in endpoints) for v in (True, None)]
    return totals


def audit(root):
    data = json.loads((root / 'timing.json').read_text())
    require(data['complete'] and not data['attributed'] and data['order'] == ORDER and
            data['dispatch_us'] == summarize(data['runs']), 'different setup or timing summary')
    for pos, r in enumerate(data['runs']):
        arm = r['arm']
        log = root / f'{pos//4}-{arm}' / 'stdout.txt'
        parts = [s.split() for s in log.read_text().splitlines()]
        values = ([float(p[4]) for p in parts] if arm in ARMS[:2]
                  else [float(p[2]) for p in parts if p and p[0] == 'frame'])
        validate_drift(r, data['images'], data['measure_drift'])
        require(r['stdout'] == digest(log)
                and r['gpu_us'] == values and sum(values)*1000 < r['elapsed_ns'], 'different worker trace')
    if 'shared' in data:
        path = root / 'endpoints.json'
        require(digest(path) == data['endpoints'] and
                shared(json.loads(path.read_text())) == data['shared'], 'changed meter')


def experiment(a):
    require(int(os.getenv('THOR_JOBS', '0')) >= 1, 'run through host_slots.py')
    os.sched_setaffinity(0, sorted(os.sched_getaffinity(0))[-1:])
    manifest = ARCHIVE / 'provenance.json'
    old = json.loads(manifest.read_text())
    capture = old['captures']['station-pan']
    base, trial = load_build(a.bin), load_build(a.trial)
    checks = json.loads(a.path_report.read_text())
    require(checks['complete'] and checks['station'] == digest(manifest) and
            checks['build'] == trial and base['bin_sha256']['zero'] == capture['zero'],
            'different trial, archive or baseline')
    sample = checks['cases']['station-pan']['zero-accum']
    same_result(sample['fixed'], sample['indexed'])
    expected = {'baseline': capture['results']['zero-accum'], 'trial': sample['display'],
                'dlss': capture['results']['dlss-rgss'], 'fsr4': capture['results']['fsr4-rgss']}
    runtime = {name: digest(getattr(a, name)) for name in ARMS[2:]}
    anchors = {}
    if a.measure_drift:
        anchors = {arm: a.measure_drift / (arm + '-rgss.rgba') for arm in ARMS[2:]}
        require(all(digest(v) == expected[k] for k, v in anchors.items()), 'incorrect prior images')
    setup = SimpleNamespace(**capture['settings'], bin=a.bin)
    clip, = timeline(setup, 'rgss')
    a.output.mkdir(mode=0o700)
    runs, spans = [], []
    evidence = {'complete': False, 'attributed': False, 'order': ORDER, 'images': expected,
                'measure_drift': bool(anchors),
                'station': digest(manifest), 'trial': digest(a.path_report), 'runtime': runtime,
                'workers': {k: base['bin_sha256'][k] for k in ('zero', 'dlss', 'fsr4')},
                'drivers': {k: digest(HERE / k) for k in ('paired_meter.py', 'host_meter.py', 'clips.py')}}
    evidence['workers']['trial'] = trial['bin_sha256']['zero']
    save(a.output / 'timing.json', evidence)
    with tempfile.TemporaryDirectory() as scratch:
        root = Path(scratch)
        src = root / 'input'
        src.mkdir()
        render(setup, clip, src, False)
        files = capture['sources']['rgss'][0]['files']
        require(clip.inspect(src) == files, 'different inputs')
        with (counters(a.energy_index) if a.energy_index is not None else nullcontext()) as read:
            if read:
                start = read()
                require(start['nvml_devices'] == 1 and all(old['libraries'][k]['gpu'].endswith(
                        ' ' + start['gpu_name']) for k in runtime.values()), 'cannot bind NVML')
            for i, row in enumerate(ORDER):
                for arm in row:
                    output = a.output / f'{i}-{arm}'
                    if read:
                        before = read()
                    begin = time.monotonic_ns()
                    if arm in ARMS[:2]:
                        recenter = arm == 'trial' and sample['fixed']['recenter_option']
                        info = run_zero(a.trial if arm == 'trial' else a.bin, clip, src, output,
                                        True, recenter=recenter)
                    else:
                        info = run_vendor(a.bin, arm, getattr(a, arm), clip, src, output)
                    elapsed = time.monotonic_ns() - begin
                    if read:
                        spans.append(interval(before, read()))
                    changed = info['rgba_sha256'] != expected[arm]
                    require(not changed or arm in anchors, 'image drift on ' + arm)
                    if arm in ARMS[2:]:
                        sign, = capture['vendor_contexts'][arm + '-rgss']
                        library = old['libraries'][runtime[arm]]
                        require(all(info[k] == v for k, v in {**sign, **library}.items()),
                                'different engine arguments')
                    else:
                        count = usage(output / 'stderr.txt', a.post_motion and arm == 'trial', clip.frames)
                        if arm == 'trial':
                            same_result(info, sample['fixed'])
                            require(count == sample.get('post_motion_sources'),
                                    'different enhanced delivery during metering')
                        counts = info['locked_total']
                        require(all(counts[f] == max(0, f-6) for f in range(24)), 'different lock schedule')
                    if changed:
                        shutil.move(output / 'out.rgba', root / f'{len(runs)}.rgba')
                    else:
                        (output / 'out.rgba').unlink()
                    runs.append(dict(arm=arm, elapsed_ns=elapsed, rgba=info['rgba_sha256'],
                                     gpu_us=info['gpu_us'], stdout=digest(output / 'stdout.txt')))
                    print(i, arm, info['rgba_sha256'][:12], 'drift' if changed else 'exact', flush=True)
            if read:
                raw = {'all': interval(start, read()), 'trials': spans}
                path = a.output / 'endpoints.json'
                save(path, raw)
                evidence.update(shared=shared(raw), endpoints=digest(path))
        require(clip.inspect(src) == files, 'source changed')
        for i, row in enumerate(runs):
            if row['rgba'] != expected[row['arm']]:
                anchor = anchors[row['arm']]
                current = root / f'{i}.rgba'
                require(digest(anchor) == expected[row['arm']] and digest(current) == row['rgba'],
                        'changed drift images')
                row['drift'] = compare(anchor, current, clip)
            validate_drift(row, expected, bool(anchors))
    require(base == load_build(a.bin) and trial == load_build(a.trial)
            and all(digest(getattr(a, k)) == v for k, v in runtime.items()), 'workers changed')
    evidence.update(complete=True, runs=runs, dispatch_us=summarize(runs))
    save(a.output / 'timing.json', evidence)
    audit(a.output)


if __name__ == '__main__':
    parser = ArgumentParser(description=__doc__)
    for name in ('bin', 'trial', 'path_report', 'output'):
        parser.add_argument(name, type=Path)
    parser.add_argument('--dlss', type=Path, required=True)
    parser.add_argument('--fsr4', type=Path, required=True)
    parser.add_argument('--energy-index', type=int)
    parser.add_argument('--post-motion', action='store_true', help='require enhanced temporal trial')
    parser.add_argument('--measure-drift', type=Path,
                        help='verified vendor RGBA directory to measure any change after the run')
    opts = parser.parse_args()
    os.umask(0o077)
    experiment(opts)
