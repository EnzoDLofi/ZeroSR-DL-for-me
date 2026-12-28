#!/usr/bin/env python3
"""Measure run-to-run RGB differences on retained source-identical captures."""
from argparse import ArgumentParser
from contextlib import ExitStack
import json
from pathlib import Path
import tempfile
import time
from types import SimpleNamespace

import numpy as np

from build import HERE, digest
from clips import load_build, require, run_vendor, run_zero
from cycles_capture import read_case
from host_meter import counters, interval
from run import render, save, timeline
from summarize import write_table


def compare(a, b, clip):
    shape = (clip.frames, clip.oh, clip.ow, 4)
    n = clip.frames * clip.oh * clip.ow
    require(a.stat().st_size == b.stat().st_size == n * 4, 'wrong repeat size')
    x = np.memmap(a, 'u1', mode='r', shape=shape)
    y = np.memmap(b, 'u1', mode='r', shape=shape)
    rgb = severe = alpha = total = maximum = 0
    for p, q in zip(x, y, strict=True):
        diff = np.abs(p.astype('i2') - q)
        peak = diff[..., :3].max(axis=-1)
        rgb += int(np.count_nonzero(peak))
        severe += int(np.count_nonzero(peak >= 64))
        alpha += int(np.count_nonzero(diff[..., 3]))
        total += int(diff[..., :3].sum())
        maximum = max(maximum, int(peak.max()))
    return [n, rgb, alpha, total / (3 * n), maximum, severe]


ARMS = ('zero-accum', 'dlss-rgss', 'fsr4-rgss')


def schedule(repeats, metered):
    if not metered:
        for arm in ARMS:
            for repeat in range(1, repeats + 1):
                yield arm, repeat
        return
    # Every complete set of three repeats puts each arm first once.
    for i in range(repeats):
        shift = i % len(ARMS)
        for arm in ARMS[shift:] + ARMS[:shift]:
            yield arm, i + 1


def replay(args, clip, path, out, arm, baseline):
    if arm == 'zero-accum':
        return run_zero(args.bin, clip, path, out, True, baseline['sharp'],
                        baseline['grid'], baseline['recenter_option'])
    vendor = arm.split('-')[0]
    observed = run_vendor(args.bin, vendor, getattr(args, vendor), clip, path, out)
    for field in ('library', 'provider', 'gpu', 'signals', 'settings', 'model'):
        require(observed.get(field) == baseline.get(field), 'different ' + field)
    return observed


def main(args):
    report = args.capture / 'report.json'
    capture = json.loads(report.read_text())
    setup = SimpleNamespace(**capture['settings'], bin=args.bin)
    require(capture['complete'] and setup.scene in ('station', 'turbine')
            and not setup.resize and setup.hud != 'post',
            'need a complete station or turbine run with in-frame or hidden HUD')
    require(bool(args.cycles) == (setup.scene == 'turbine'), 'supply --cycles for turbine only')
    if args.cycles:
        setup.cycles = args.cycles
        setup.engine = read_case(setup)
        require(setup.engine == capture['engine'], 'different engine capture')
    require(load_build(args.bin)['bin_sha256'] == capture['build']['bin_sha256'], 'changed executables')
    require(1 <= args.repeats <= 20, 'invalid repeat count')
    args.output.mkdir(mode=0o700)
    clip, = timeline(setup, 'rgss')
    rows = []
    metered = args.energy_index is not None
    with tempfile.TemporaryDirectory(dir=args.output) as temp, ExitStack() as stack:
        path = Path(temp)
        render(setup, clip, path, False)
        require(clip.inspect(path) == capture['sources']['rgss'][0]['files'], 'changed repeat input')
        for arm in ARMS:
            ref = args.capture / (arm + '.rgba')
            require(digest(ref) == capture['results'][arm]['sha256'], 'changed retained image')
        if metered:
            read = stack.enter_context(counters(args.energy_index))
            gpu = read()['gpu_name']
            for name in ARMS[1:]:
                segment, = capture['results'][name]['segments']
                require(segment['gpu'].endswith(' ' + gpu), 'wrong NVML device for this provider')
            measurements = dict(schema=1, report_sha256=digest(report), complete=False, attributed=False,
                                driver={k: digest(HERE / k) for k in ('repeat.py', 'host_meter.py')},
                                intervals=[])
        for arm, i in schedule(args.repeats, metered):
            ref = args.capture / (arm + '.rgba')
            result = capture['results'][arm]
            baseline, = result['segments']
            out = args.output / f'{arm}-{i}'
            if metered:
                before = read()
                start_ns = time.monotonic_ns()
            observed = replay(args, clip, path, out, arm, baseline)
            if metered:
                elapsed_ns = time.monotonic_ns() - start_ns
                energy = interval(before, read())
                energy.update(arm=arm, repeat=i, frames=clip.frames, observed_sha256=observed['rgba_sha256'],
                              same_image=observed['rgba_sha256'] == result['sha256'],
                              replay_and_validation_ns=elapsed_ns, dispatch_us=observed['gpu_us'])
                measurements['intervals'].append(energy)
            generated = out / 'out.rgba'
            stats = compare(ref, generated, clip)
            rows.append([arm, i, *stats, result['sha256'], observed['rgba_sha256']])
            print(arm, i, *stats, flush=True)
            generated.unlink()
    if metered:
        measurements['complete'] = True
        save(args.output / 'shared_energy.json', measurements)
    write_table(args.output / 'repeats.csv',
                ['arm', 'repeat', 'pixels', 'rgb_changed', 'alpha_changed', 'mae', 'largest_rgb',
                 'severe', 'original_sha256', 'repeat_sha256'], rows)


if __name__ == '__main__':
    p = ArgumentParser(description=__doc__)
    p.add_argument('bin', type=Path)
    p.add_argument('capture', type=Path)
    p.add_argument('output', type=Path)
    p.add_argument('--dlss', type=Path, required=True)
    p.add_argument('--fsr4', type=Path, required=True)
    p.add_argument('--repeats', type=int, default=3)
    p.add_argument('--cycles', type=Path, help='corresponding turbine cache directory')
    p.add_argument('--energy-index', type=int, help='optional shared-domain metering on this NVML GPU')
    main(p.parse_args())
