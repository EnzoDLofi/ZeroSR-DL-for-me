#!/usr/bin/env python3
"""Condense paired captures while keeping clips, timings and repeats distinct."""
from argparse import ArgumentParser
import csv
import itertools
import json
from pathlib import Path
import numpy as np

from build import digest
from clips import require
from suite import PATHS
import phase
from station import PRIMARY as STATION
from station_checks import validate, windows

FIELDS = ['mae', 'psnr', 'luma_rmse', 'linear_rmse', 'severe_ppm', 'detail',
          'hf_ratio', 'match_gain', 'matched_luma_rmse', 'matched_hf_rmse',
          'bright_error', 'dark_error', 'lost_fraction', 'tracked', 'flicker']
PRIMARY = [f'{scene}-{camera}' for scene, camera, _, _ in PATHS]
COMPARATORS = ('zero-center', 'zero-current', 'dlss-rgss', 'fsr4-rgss', 'dlss-halton', 'fsr4-halton')
PAIRED = ('mae', 'psnr', 'severe_ppm', 'matched_luma_rmse', 'matched_hf_rmse',
          'detail', 'lost_fraction', 'flicker')


def write_table(path, header, rows):
    with path.open('x', newline='') as file:
        writer = csv.writer(file, lineterminator='\n')
        writer.writerow(header)
        for row in rows:
            writer.writerow([f'{x:.7g}' if isinstance(x, float) else x for x in row])


def ci6(differences):
    """Exact percentile interval of the empirical six-clip resampling distribution."""
    require(len(differences) == 6, 'expected six 3D camera paths')
    means = np.asarray(list(itertools.product(differences, repeat=6))).mean(axis=1)
    return list(map(float, np.percentile(means, [2.5, 97.5])))


def paired(runs):
    require(all(name in runs for name in PRIMARY), 'missing primary cases')
    first = runs[PRIMARY[0]]
    for name, (scene, camera, seed, hud) in zip(PRIMARY, PATHS, strict=True):
        data = runs[name]
        s = data['settings']
        require((s['scene'], s['camera'], s['seed'], s['hud']) == (scene, camera, seed, hud),
                'incorrect path assignment ' + name)
        for field in ('input', 'display', 'frames', 'warm', 'fps', 'bias', 'resize', 'spp'):
            require(s[field] == first['settings'][field], 'different primary ' + field)
        require(data['build'] == first['build'], 'mixed primary builds')
        require({'rgss', 'off', 'halton'} <= set(data['sources']), 'missing pattern ' + name)
    return paired_rows(runs, PRIMARY)


def paired_rows(runs, primary):
    rows = []
    for arm in COMPARATORS:
        for key in PAIRED:
            diffs = []
            for name in primary:
                results = runs[name]['results']
                ours = results['zero-accum']['settled'][key]
                theirs = results[arm]['settled'][key]
                require(ours is not None and theirs is not None, 'missing paired endpoint')
                diffs.append(ours - theirs)
            rows.append([arm, key, float(np.mean(diffs)), *ci6(diffs), *diffs])
    return rows


def summarize(args):
    args.output.mkdir(mode=0o700)
    runs, quality, timing, classes, exposures = {}, [], [], [], []
    cycles = []
    provenance = {'builds': {}, 'captures': {}, 'libraries': {}}
    for suite in args.suites:
        names = [n for n, _ in json.loads((suite / 'commands.json').read_text())]
        for name in names:
            require(name not in runs, 'duplicate scenario ' + name)
            report = suite / name / 'report.json'
            data = runs[name] = json.loads(report.read_text())
            require(data['complete'], 'interrupted case ' + name)
            build = data['build']
            identity = build['bin_sha256']['zero']
            provenance['builds'][identity] = build
            record = provenance['captures'][name] = {
                k: data[k] for k in ('settings', 'driver', 'textures', 'sources', 'reference')}
            record.update(zero=identity, report_sha256=digest(report), results={})
            if 'engine' in data:
                record['engine'] = data['engine']
            if 'previous_report_sha256' in data:
                record['previous_report_sha256'] = data['previous_report_sha256']
            for arm, result in data['results'].items():
                s = result['settled']
                trace = result['segments']
                locked = sum(part['locked_total'][-1] for part in trace if 'locked_total' in part)
                record['results'][arm] = result['sha256']
                if 'cycles' in result:
                    sha = result['phase_sha256']
                    require(provenance.setdefault('phase_sha256', sha) == sha, 'mixed phase binaries')
                    cycles.extend([[name, *values] for values in result['cycles']])
                if 'before_hud_sha256' in result:
                    record.setdefault('before_hud', {})[arm] = result['before_hud_sha256']
                if (args.station or 'engine' in data) and arm == 'zero-accum':
                    record['zero_settings'] = {k: trace[0][k] for k in ('grid', 'sharp', 'recenter_option')}
                quality.append([name, arm, *[s[k] for k in FIELDS], *s['worst32'],
                                result['whole']['mae'], result['whole']['flicker'],
                                locked if arm == 'zero-accum' else None])
                for cls, values in s['classes'].items():
                    classes.append([name, arm, cls, values['pixels'], *[values[k] for k in FIELDS]])
                for item in s['trail']:
                    exposures.append([name, arm, item['age'], item['pixels'],
                                      item['directed_error'], item['old_color_fraction']])
                for part in trace:
                    if 'library' in part:
                        lib = part['library']
                        summary = {'library': lib, 'provider': part['provider'], 'gpu': part['gpu']}
                        provenance['libraries'][lib['binary_sha256']] = summary
                        context = {k: part[k] for k in ('model', 'settings', 'signals') if k in part}
                        record.setdefault('vendor_contexts', {}).setdefault(arm, []).append(context)
                if 'gpu_us' in result:
                    timing.append([name, arm, *[result['gpu_us'][k] for k in ('p50', 'p95', 'p99')]])
    write_table(args.output / 'quality.csv',
                ['case', 'arm', *FIELDS, 'worst_frame', 'worst32_mae', 'x', 'y',
                 'whole_mae', 'whole_flicker', 'locked_including_cold'], quality)
    write_table(args.output / 'classes.csv', ['case', 'arm', 'class', 'pixels', *FIELDS], classes)
    write_table(args.output / 'exposure.csv',
                ['case', 'arm', 'age', 'pixels', 'directed_error', 'old_color_fraction'], exposures)
    write_table(args.output / 'timing.csv', ['case', 'arm', 'p50_us', 'p95_us', 'p99_us'], timing)
    if cycles:
        write_table(args.output / 'cycles.csv', ['case', *phase.HEADER], cycles)
    if args.station:
        validate(runs, args.wave)
        provenance['station_wave'] = args.wave
    if getattr(args, 'cycles', False):
        from cycles_capture import validate_suite
        validate_suite(runs)
    if args.station or getattr(args, 'cycles', False):
        write_table(args.output / 'windows.csv',
                    ['case', 'arm', 'first', 'last', 'mae', 'psnr', 'severe_ppm', 'tracked',
                     'flicker', 'locked'], windows(runs))
    if args.primary or args.station:
        cases = list(STATION) if args.station else PRIMARY
        write_table(args.output / 'paired.csv',
                    ['subtract_arm', 'metric', 'mean_delta', 'boot_p2.5', 'boot_p97.5', *cases],
                    paired_rows(runs, cases) if args.station else paired(runs))
    (args.output / 'provenance.json').write_text(
        json.dumps(provenance, sort_keys=True, indent=2, allow_nan=False) + '\n')


if __name__ == '__main__':
    p = ArgumentParser(description=__doc__)
    p.add_argument('output', type=Path)
    p.add_argument('suites', nargs='+', type=Path)
    group = p.add_mutually_exclusive_group()
    group.add_argument('--primary', action='store_true', help='require all six 3D paths')
    group.add_argument('--station', action='store_true', help='check the station paths and controls')
    group.add_argument('--cycles', action='store_true', help='check the three Blender engine paths')
    p.add_argument('--wave', type=int, default=0, help='expected station wave')
    args = p.parse_args()
    require(not args.wave or args.station, 'wave requires --station')
    summarize(args)
