"""Check a 1080p walk across four source sizes and export path-free paired measurements."""
import argparse
import csv
import json
import math
import re
from pathlib import Path

import numpy as np
import phase
from build import HERE, digest
from clips import Clip, parse_fsr, require
from cycles_capture import PATTERNS
from host_meter import interval
from measure import quality, summarize
from repeat import ARMS, schedule
from station_checks import SOURCE, TRUTH, VENDORS, ZERO, check_arms
from summarize import write_table

SIZES = ((960, 540), (1280, 720), (1600, 900), (1920, 1080))
MODES = (0, 2, 2, 5)
PROVIDERS = ('dlss-native ', 'fsr4-vk 4.1.1 Vulkan INT8 17700776144959180801')
METRICS = ('psnr', 'mae', 'severe_ppm', 'linear_rmse', 'flicker', 'luma_rmse', 'hf_ratio',
           'matched_luma_rmse', 'detail')
QUALITY = ['input', 'arm', *METRICS, 'newly_exposed_trail', 'worst32', 'locked', 'image_sha256']
TIMING = ['input', 'arm', 'samples', 'p50_us', 'p95_us', 'p99_us', 'same_repeats',
          'max_rgb_changes', 'max_rgb_delta', 'max_rgb_mae', 'max_large_changes']


def settings(scene, size):
    world = {'seed': 7351, 'hud': 'blink', 'effect': 'base', 'spp': 256} if scene == 'station' else {
        'seed': 18121, 'hud': 'hidden', 'spp': 16}
    return {'scene': scene, 'input': list(size), 'display': [1920, 1080], 'frames': 24, 'warm': 12,
            'fps': 30., 'camera': 'walk', 'bias': '0', 'resize': None, 'change': 12, **world}


def check_dimensions(data, scene, size):
    require(data['schema'] == 1 and data['complete'] and data['settings'] == settings(scene, size),
            'different walk or incomplete report')
    require(set(data['sources']) == set(PATTERNS) and set(data['reference']) == TRUTH and
            set(data['results']) == {'native', *ZERO, *(v + '-' + p for v in VENDORS for p in PATTERNS)},
            'missing inputs, truth or controls')
    for pattern in PATTERNS:
        item, = data['sources'][pattern]
        require(item['clip'] == {'first': 0, 'iw': size[0], 'ih': size[1], 'ow': 1920, 'oh': 1080,
                'frames': 24, 'fps': 30., 'pattern': pattern, 'resets': [0]} and item['lod'] == 0 and
                set(item['files']) == SOURCE, 'different labeling, reset, LOD or signals')
    for key in ('ledger.txt', 'source.txt', 'in.rgba'):
        require(len({data['sources'][p][0]['files'][key] for p in PATTERNS}) == len(PATTERNS),
                'jitter patterns reused the same source')
    require(all(not data['results'][z]['segments'][0]['recenter_option'] for z in ZERO),
            'unexpected control option')
    for pattern in PATTERNS:
        left, right = (data['results'][v + '-' + pattern]['segments'][0] for v in VENDORS)
        require(left['provider'].startswith(PROVIDERS[0]) and right['provider'] == PROVIDERS[1] and
                left['gpu'] == right['gpu'] and right['model']['profile'] == 'exact' and
                right['model']['passes_per_trace'] == 12 and right['model']['traced'] > 0 and
                right['library']['payloads_verified'] == 618 and right['library']['spirv_payloads'] == 614 and
                right['library']['windows_payloads'] == 0, 'mixed provider, GPU or incomplete compatibility trace')
        line, = left['settings']
        mode, w, h, x0, y0, x1, y1 = map(int, line.split())
        require(mode == MODES[SIZES.index(size)] and x0 <= size[0] <= x1 and y0 <= size[1] <= y1 and
                x0 <= w <= x1 and y0 <= h <= y1, 'unexpected DLSS mode or unsupported size')


def dimensions(size):
    return f'{size[0]}x{size[1]}'


def check_walk(runs, scene):
    sizes = SIZES if scene == 'station' else SIZES[:3]
    require(set(runs) == {dimensions(size) for size in sizes}, 'incomplete walk')
    check_arms(runs)
    base = runs[dimensions(SIZES[1])]
    for size in sizes:
        item = runs[dimensions(size)]
        check_dimensions(item, scene, size)
        require(item['reference'] == base['reference'] and
                item['results']['native']['sha256'] == base['results']['native']['sha256'],
                'common truth, motion, surfaces or native AA changed')
        for vendor in VENDORS:
            identity = base['results'][vendor + '-rgss']['segments'][0]
            first = item['results'][vendor + '-rgss']['segments'][0]
            for pattern in PATTERNS:
                candidate = item['results'][vendor + '-' + pattern]['segments'][0]
                require(all(candidate.get(k) == identity.get(k) for k in ('library', 'provider', 'signals', 'model'))
                        and candidate.get('settings') == first.get('settings'), 'different provider configuration')
        for pattern in ('rgss', 'off'):
            require(item['sources'][pattern][0]['files']['ledger.txt'] ==
                    base['sources'][pattern][0]['files']['ledger.txt'], 'different four-phase or centered labels')


def verify_metrics(folder, name, result):
    rows = [json.loads(line) for line in (folder / (name + '.jsonl')).read_text().splitlines()]
    require([r['frame'] for r in rows] == list(range(24)) and
            all(r['stats'][-1][0] == 1920*1080 for r in rows) and
            [quality(r['stats'][-1]) for r in rows] == result['per_frame'] and
            summarize(rows) == result['whole'] and summarize(rows[12:]) == result['settled'],
            'partial scores or changed quality metrics')
    if name != 'native':
        segment, = result['segments']
        require(segment['rgba_sha256'] == result['sha256'], 'provider output mismatch')


def check_logs(folder, size, data):
    presets = ('performance', 'quality', 'native', 'native')
    dims = tuple(data['settings']['input'])
    preset = presets[SIZES.index(dims)]
    proofs = {}
    for pattern in PATTERNS:
        for key in VENDORS:
            name = key + '-' + pattern
            path = folder / (name + '-stdout.txt')
            segment = data['results'][name]['segments'][0]
            lines = path.read_text().splitlines()
            require(all(lines.count(k + ' ' + segment[k]) == 1 for k in ('signals', 'gpu', 'provider')) and
                    (key != 'dlss' or lines.count('settings ' + segment['settings'][0]) == 1) and
                    [line.split()[1:] for line in lines if line.startswith('frame ')] == [
                        [str(i), format(us, '.3f'), str(int(i == 0))] for i, us in enumerate(segment['gpu_us'])]
                    and len(segment['gpu_us']) == 24, 'changed provider trace')
            proofs[path.name] = digest(path)
        path = folder / ('fsr4-' + pattern + '-fsr4.log')
        log = path.read_text()
        require(parse_fsr(log) == data['results']['fsr4-' + pattern]['segments'][0]['model'] and
                f'max_render_size={size} max_output_size=1920x1080 initial_preset={preset} ' in log and
                f'initial_preset={preset} motion_resolution=render depth=inverted exposure=external ' in log and
                "weights_asset='__fsr4_embedded__/int8/models/4.1.1/weights_standard.bin'" in log,
                'wrong compatibility profile or model family')
        pattern_trace = re.findall(
            rf'\[dispatch\] index=(\d+) parameters render={size} output_size=1920x1080 '
            r'frame_time_ms=33\.3333 pre_exposure=1 reset=(\d) jitter=([^,]+),(\S+) '
            r'mv_scale=1,1 vertical_fov_radians=1\b', log)
        clip = Clip(*dims, 1920, 1080, 24, 30., pattern)
        require(len(pattern_trace) == 3, 'missing compatibility dispatch labels')
        for i, (idx, reset, x, y) in enumerate(pattern_trace):
            dx, dy = clip.offset(i)
            require(int(idx) == i and int(reset) == int(i == 0) and abs(float(x) - dx) < 1e-6 and
                    abs(float(y) - dy) < 1e-6, 'wrong sampled motion labels')
        proofs[path.name] = digest(path)
    return preset, proofs


def summarize_scores(root, runs):
    scores, cycles = [], []
    tracks, builds = {}, set()
    for size, data in runs.items():
        for name, result in sorted(data['results'].items()):
            verify_metrics(root / size, name, result)
            settled = result['settled']
            locked = result['segments'][0]['locked_total'][-1] if name == 'zero-accum' else None
            scores.append([size, name, *(settled[k] for k in METRICS), settled['trail'][0]['directed_error'],
                           settled['worst32'][1], locked, result['sha256']])
            if name not in phase.ARMS + phase.EXTRA:
                continue
            builds.add(result['phase_sha256'])
            total = {}
            for row in result['cycles']:
                arm, group, n, area, *rest = row
                require(arm == name and tracks.setdefault(group, (n, area)) == (n, area),
                        'different cycle track support')
                if group == 'all':
                    total[rest[-2]] = n
                    cycles.append([size, *row])
            require(set(total) == {'raw', 'matched'} and total['raw'] > 0, 'missing contrast measurement')
    require(len(builds) == 1 and len(cycles) == len(runs)*12, 'mixed phase builds or missing measurements')
    return scores, cycles, builds.pop()


def meter(root, size, data):
    folder = root / ('meter-' + size)
    table, endpoints = folder / 'repeats.csv', folder / 'shared_energy.json'
    measured = json.loads(endpoints.read_text())
    require(measured['complete'] and not measured['attributed'] and measured['schema'] == 1 and
            measured['report_sha256'] == digest(root / size / 'report.json') and
            measured['driver'] == {k: digest(HERE / k) for k in ('repeat.py', 'host_meter.py')},
            'different timing sample or attribution')
    with table.open() as src:
        rows = list(csv.DictReader(src))
    samples = {arm: [] for arm in ARMS}
    changes = {arm: [] for arm in ARMS}
    clocks = []
    end = 0
    for (arm, i), run, row in zip(schedule(3, True), measured['intervals'], rows, strict=True):
        observed, original = run['observed_sha256'], data['results'][arm]['sha256']
        require((row['arm'], int(row['repeat'])) == (run['arm'], run['repeat']) == (arm, i) and
                run['frames'] == len(run['dispatch_us']) == 24 and
                int(row['pixels']) == 24*1920*1080 and row['original_sha256'] == original and
                row['repeat_sha256'] == observed and all(math.isfinite(v) and v > 0 for v in run['dispatch_us']),
                'changed run order, image or timing')
        changed, alpha, peak, severe = (int(row[k]) for k in ('rgb_changed', 'alpha_changed',
                                                             'largest_rgb', 'severe'))
        mae = float(row['mae'])
        n = int(row['pixels'])
        require((original == observed) == run['same_image'] == (changed == alpha == 0) and
                0 <= severe <= changed <= n and 0 <= alpha <= n and 0 <= mae <= peak <= 255 and
                (mae == 0) == (changed == 0) == (peak == 0) and (peak >= 64) == (severe > 0),
                'invalid image differences')
        changes[arm].append((run['same_image'], changed, peak, mae, severe))
        before, after = run['before'], run['after']
        require(end < before['time_ns'] and
                all(run[k] == v for k, v in interval(before, after).items()) and
                0 < run['replay_and_validation_ns'] <= after['time_ns'] - before['time_ns'],
                'inconsistent or overlapping meter intervals')
        end = after['time_ns']
        clocks.extend((before, after))
        samples[arm].extend(run['dispatch_us'][12:])
    timing = []
    for arm in ARMS:
        equal, *delta = zip(*changes[arm], strict=True)
        quantiles = np.percentile(samples[arm], (50, 95, 99)).tolist()
        timing.append([size, arm, len(samples[arm]), *quantiles, sum(equal), *map(max, delta)])
    energy = {'timing_sha256': digest(endpoints), 'repeats_sha256': digest(table), 'attributed': False}
    for key in ('gpu_name', 'nvml_devices', 'driver', 'gpu_index'):
        values = {r[key] for r in clocks}
        require(len(values) == 1, 'different energy domain')
        energy[key] = values.pop()
    require(data['results']['dlss-rgss']['segments'][0]['gpu'].endswith(' ' + energy['gpu_name']),
            'different measured GPU')
    for key in ('graphics_clients', 'compute_clients'):
        energy[key] = [sum(r[key] is True for r in clocks), sum(r[key] is None for r in clocks), len(clocks)]
    for key in ('graphics_mhz', 'gpu_utilization_pct'):
        values = [r[key] for r in clocks]
        energy[key] = [min(values), max(values)]
    for key in ('seconds', 'gpu_joules', 'cpu_package_joules'):
        values = [r[key] for r in measured['intervals']]
        energy[key] = math.fsum(values) if None not in values else None
    return timing, energy


def previous(path, item):
    reference = json.loads(path.read_text())
    require(reference['complete'] and all(item[name] == reference[name] for name in
            ('schema', 'settings', 'build', 'textures', 'sources', 'reference')) and
            item['results'].keys() == reference['results'].keys(), 'changed 720p input, target or build')
    changed = {}
    for name, result in item['results'].items():
        before = reference['results'][name]
        for a, b in zip(before['segments'], result['segments'], strict=True):
            for key in a.keys() | b.keys():
                if key not in ('gpu_us', 'rgba_sha256'):
                    require(a[key] == b[key], '720p changed provider context')
        if before['sha256'] != result['sha256']:
            changed[name] = {'previous': before['sha256'], 'current': result['sha256'],
                             'delta': {k: result['settled'][k] - before['settled'][k] for k in METRICS}}
    return {'report_sha256': digest(path), 'changed': changed}


def main(args):
    root = args.root
    sizes = SIZES if args.scene == 'station' else SIZES[:3]
    reports = {dimensions(s): root / dimensions(s) / 'report.json' for s in sizes}
    runs = {s: json.loads(path.read_text()) for s, path in reports.items()}
    check_walk(runs, args.scene)
    scores, cycles, binary = summarize_scores(root, runs)
    base = runs['1280x720']
    binding = {'schema': 1, 'common': {k: v for k, v in base['settings'].items() if k != 'input'},
               'reference': base['reference'], 'native': base['results']['native']['sha256'],
               'build': base['build']['bin_sha256'], 'driver': base['driver'], 'phase': binary,
               'providers': {}, 'captures': {}, 'tables': {}, 'scales_sha256': digest(HERE / 'scales.py')}
    if args.previous:
        binding['previous'] = previous(args.previous, base)
    for key in ('dlss-rgss', 'fsr4-rgss'):
        part, = base['results'][key]['segments']
        binding['providers'][key] = {k: part[k] for k in ('gpu', 'provider', 'signals', 'library', 'model')
                                      if k in part}
    timings = []
    for size, report in reports.items():
        data = runs[size]
        record = {'report_sha256': digest(report), 'files': {k: v[0]['files'] for k, v in data['sources'].items()},
                  'ngx': data['results']['dlss-rgss']['segments'][0]['settings'][0]}
        record['fsr_preset'], record['trace_sha256'] = check_logs(root / size, size, data)
        if args.energy:
            rows, record['shared'] = meter(root, size, data)
            timings.extend(rows)
        if 'engine' in data:
            record['index_sha256'] = data['engine']['index_sha256']
        binding['captures'][size] = record
    args.output.mkdir(mode=0o700)
    for name, fields, rows in (('quality', QUALITY, scores), ('cycles', ['input', *phase.HEADER], cycles),
                               ('dispatch', TIMING, timings)):
        if rows:
            path = args.output / (name + '.csv')
            write_table(path, fields, rows)
            binding['tables'][name] = digest(path)
    path = args.output / 'provenance.json'
    with path.open('x') as out:
        json.dump(binding, out, indent=2, sort_keys=True, allow_nan=False)
        out.write('\n')
    print('PASS measured walks', len(runs), digest(path))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('root', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--scene', choices=('station', 'turbine'), default='station')
    parser.add_argument('--energy', action='store_true', help='check all three rotated trials per size')
    parser.add_argument('--previous', type=Path, help='prior 1280x720 report.json')
    main(parser.parse_args())
