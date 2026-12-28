"""Reject mismatched camera trajectories, signals, dimensions and stale metering."""
import csv
import json
import tempfile
import unittest
from pathlib import Path

from build import HERE
from repeat_trace import normalize, untimed
from scales import (
    MODES,
    PATTERNS,
    PROVIDERS,
    SIZES,
    SOURCE,
    TRUTH,
    VENDORS,
    ZERO,
    check_walk,
    digest,
    dimensions,
    interval,
    meter,
    schedule,
    settings,
)


def scene(size):
    data = {'schema': 1, 'complete': True, 'settings': settings('station', size), 'build': {}, 'driver': {},
            'textures': 'station', 'reference': dict.fromkeys(TRUTH, 'same'), 'sources': {}, 'results': {}}
    outputs = data['results']
    outputs['native'] = {'per_frame': [0]*24, 'sha256': 'native'}
    for arm in ZERO:
        options = {'grid': 'any', 'sharp': 0., 'temporal': arm == 'zero-accum', 'recenter_option': False}
        outputs[arm] = {'segments': [options], 'per_frame': [0]*24}
    for pattern in PATTERNS:
        clip = {'first': 0, 'iw': size[0], 'ih': size[1], 'ow': 1920, 'oh': 1080, 'frames': 24,
                'fps': 30., 'pattern': pattern, 'resets': [0]}
        data['sources'][pattern] = [{'clip': clip, 'files': dict.fromkeys(SOURCE, pattern), 'lod': 0.}]
        for i, vendor in enumerate(VENDORS):
            provider = {'signals': 'all reactive 1', 'gpu': 'id GPU', 'provider': PROVIDERS[i],
                        'library': {'payloads_verified': 618, 'spirv_payloads': 614, 'windows_payloads': 0,
                                    'binary_sha256': vendor},
                        'settings': [f'{MODES[SIZES.index(size)]} 1280 720 960 540 1920 1080'],
                        'model': {'profile': 'exact', 'passes_per_trace': 12, 'traced': 3}}
            outputs[vendor + '-' + pattern] = {'segments': [provider], 'per_frame': [0]*24}
    return data


def energy(folder):
    target = folder / 'meter-test'
    target.mkdir()
    data = scene(SIZES[1])
    report = folder / 'test/report.json'
    report.parent.mkdir()
    report.write_text('original capture')
    source = {'schema': 1, 'complete': True, 'attributed': False, 'report_sha256': digest(report),
              'driver': {k: digest(HERE / k) for k in ('repeat.py', 'host_meter.py')}, 'intervals': []}
    samples = []
    for k, (arm, index) in enumerate(schedule(3, True)):
        t = 1000 + 1000*k
        a = {'time_ns': t, 'gpu_mj': t, 'packages': {}, 'gpu_name': 'GPU', 'gpu_index': 0,
             'driver': 'test', 'graphics_clients': False, 'compute_clients': True, 'gpu_utilization_pct': 30,
             'graphics_mhz': 1000, 'nvml_devices': 1}
        b = dict(a, time_ns=t+100, gpu_mj=t+100)
        source['intervals'].append({**interval(a, b), 'arm': arm, 'repeat': index, 'observed_sha256': 'ok',
                                    'same_image': True, 'frames': 24, 'dispatch_us': [22]*12 + [100]*12,
                                    'replay_and_validation_ns': 100})
        data['results'][arm]['sha256'] = 'ok'
        samples.append([arm, index, 24*1920*1080, 0, 0, 0, 0, 0, 'ok', 'ok'])
    fields = ['arm', 'repeat', 'pixels', 'rgb_changed', 'alpha_changed', 'mae', 'largest_rgb',
              'severe', 'original_sha256', 'repeat_sha256']
    with (target / 'repeats.csv').open('x') as f:
        csv.writer(f).writerows([fields, *samples])
    return target / 'shared_energy.json', source, data


class ScaleTests(unittest.TestCase):
    def test_stored_tables(self):
        path = HERE / 'evidence/scales'
        data = json.loads((path / 'provenance.json').read_text())
        self.assertEqual(set(data['captures']), {dimensions(size) for size in SIZES})
        for key, rows in (('quality', 40), ('cycles', 48), ('dispatch', 12)):
            table = path / (key + '.csv')
            self.assertEqual(digest(table), data['tables'][key])
            with table.open() as src:
                entries = list(csv.DictReader(src))
            self.assertEqual(len(entries), rows)
            if key == 'dispatch':
                self.assertTrue(all(int(r['samples']) == 36 for r in entries))
            if key == 'quality':
                for row in entries:
                    if row['arm'] == 'native':
                        self.assertEqual(row['image_sha256'], data['native'])
        for item in data['captures'].values():
            self.assertFalse(item['shared']['attributed'])
            self.assertEqual(len(item['trace_sha256']), 9)

    def test_trace_identity(self):
        sample = ('[2026-12-27 02:04:06.170 UTC] context=0x123456789a handle=0x1111111111 '
                  'layout=0x1 view=0x1111111111 reset=1')
        expected = normalize(sample)
        other = sample.replace('02:04', '12:34').replace('1111111111', '2222222222')
        self.assertEqual(expected, normalize(other))
        self.assertNotEqual(expected, normalize(sample.replace('view=0x11', 'view=0x24')))
        self.assertNotEqual(expected, normalize(sample.replace('123456789a', '123456789b')))
        self.assertNotEqual(expected, normalize(sample.replace('layout=0x1', 'layout=0x2')))
        self.assertNotEqual(expected, normalize(sample.replace('reset=1', 'reset=0')))
        with self.assertRaisesRegex(ValueError, 'format'):
            normalize(sample[1:])

    def test_trace_clock(self):
        trace = '\n'.join(f'frame {i} 1.5 {int(i==0)}' for i in range(24))
        base = untimed(trace, 'dlss-rgss', [1.5]*24)
        self.assertEqual(base, untimed(trace.replace('1.5', '5.2'), 'dlss-rgss', [5.2]*24))
        self.assertNotEqual(base, untimed(trace.replace('1.5 1', '1.5 0'), 'dlss-rgss', [1.5]*24))
        with self.assertRaisesRegex(ValueError, 'times'):
            untimed(trace, 'dlss-rgss', [5.2]*24)

    def test_anchor(self):
        runs = {dimensions(size): scene(size) for size in SIZES}
        check_walk(runs, 'station')
        runs['1920x1080']['reference']['truth.rgba'] = 'wrong'
        with self.assertRaisesRegex(ValueError, 'common truth'):
            check_walk(runs, 'station')
        runs.pop('1920x1080')
        with self.assertRaisesRegex(ValueError, 'incomplete walk'):
            check_walk(runs, 'station')

    def test_provider(self):
        runs = {dimensions(size): scene(size) for size in SIZES}
        outputs = runs['960x540']['results']
        settings = outputs['dlss-off']['segments'][0]['settings']
        settings[0] = '2 1280 720 960 540 1920 1080'
        with self.assertRaisesRegex(ValueError, 'DLSS mode'):
            check_walk(runs, 'station')
        settings[0] = '0 960 540 960 540 1920 1080'
        outputs['fsr4-halton']['segments'][0]['model']['traced'] = 0
        with self.assertRaisesRegex(ValueError, 'compatibility'):
            check_walk(runs, 'station')

    def test_meter(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path, record, case = energy(root)
            path.write_text(json.dumps(record))
            rows, status = meter(root, 'test', case)
            self.assertEqual([row[2:7] for row in rows], [[36, 100, 100, 100, 3]]*3)
            self.assertEqual(status['compute_clients'], [18, 0, 18])
            self.assertAlmostEqual(status['gpu_joules'], .9)
            record['intervals'][0]['same_image'] = False
            path.write_text(json.dumps(record))
            with self.assertRaisesRegex(ValueError, 'differences'):
                meter(root, 'test', case)
            record['intervals'][0]['same_image'] = True
            record['intervals'][0]['gpu_joules'] = 1.
            path.write_text(json.dumps(record))
            with self.assertRaisesRegex(ValueError, 'meter intervals'):
                meter(root, 'test', case)
            record['attributed'] = True
            path.write_text(json.dumps(record))
            with self.assertRaisesRegex(ValueError, 'attribution'):
                meter(root, 'test', case)


if __name__ == '__main__':
    unittest.main()
