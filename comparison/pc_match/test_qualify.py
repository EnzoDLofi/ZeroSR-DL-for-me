"""Check configuration, delivery counts and metric direction with synthetic inputs."""
import csv
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import attach_meter
import qualify
from build import HERE, digest
from post_mode import usage
from qualification_report import summary
from temporal_bounds import PRIMARY, QUALITY, overlap, paired, world_intervals, world_spatial, world_check


class Qualification(unittest.TestCase):
    def test_later_meter_needs_matching_binaries_and_images(self):
        trial = {'zero': 'candidate'}
        base = {'zero': 'original', 'dlss': 'dlss', 'fsr4': 'fsr4'}
        providers = {'dlss': 'linux', 'fsr4': 'int8'}
        images = dict(baseline='old', trial='new', dlss='a', fsr4='b')
        row = {'zero-accum': 'old', 'dlss-rgss': 'a', 'fsr4-rgss': 'b'}
        setup = dict(adapters={'build': base, 'providers': {k: dict(binary=v) for k, v in providers.items()}},
                     archive={'captures': {'station-pan': {'results': row}}},
                     sample={'display': 'new'}, trial=trial['zero'])
        meter = dict(workers=dict(base, trial=trial['zero']), runtime=providers, images=images,
                     drivers={k: digest(HERE/k) for k in ('paired_meter.py', 'host_meter.py', 'clips.py')})
        attach_meter.match(meter, **setup)
        for section, items in meter.items():
            for key in items:
                changed = {**meter, section: {**items, key: 'other'}}
                with self.subTest(section=section, key=key), self.assertRaises(ValueError):
                    attach_meter.match(changed, **setup)

    def test_gradient_baseline_is_opt_in_and_bound(self):
        self.assertIsNone(qualify.spatial_controls(None))
        with self.assertRaisesRegex(ValueError, 'different spatial control'):
            qualify.spatial_controls('0' * 64)
        controls = qualify.spatial_controls(qualify.GRADIENT_PIN)
        self.assertEqual(len(controls), 23)
        old = {'results': {'zero-center': 'old'}}
        for name, arms in controls.items():
            self.assertEqual(set(arms), {'zero-accum', 'zero-center', 'zero-current'})
            image = arms['zero-center']['display']
            qualify.check_spatial(controls, name, 'zero-center', image, old)
            with self.assertRaisesRegex(ValueError, 'non-temporal output'):
                qualify.check_spatial(controls, name, 'zero-center', 'old', old)
            with self.assertRaisesRegex(ValueError, 'non-temporal output'):
                qualify.check_spatial(None, name, 'zero-center', image, old)
        qualify.check_spatial(None, name, 'zero-center', 'old', old)

    def test_precision_control_checks_both_spatial_arms(self):
        nearest = qualify.spatial_controls(qualify.PRECISION_PIN)
        old = qualify.spatial_controls(qualify.GRADIENT_PIN)
        self.assertEqual(old.keys(), nearest.keys())
        self.assertNotEqual(qualify.PRECISION_PIN, qualify.GRADIENT_PIN)
        for case, arms in nearest.items():
            self.assertEqual(old[case].keys(), arms.keys())
            for kind in ('zero-center', 'zero-current'):
                img = arms[kind]['display']
                qualify.check_spatial(nearest, case, kind, img, {})
                with self.assertRaisesRegex(ValueError, 'non-temporal output'):
                    qualify.check_spatial(nearest, case, kind, 'unrelated', {})

    def test_zero_flicker_is_a_measurement(self):
        same = dict(psnr=35, flicker=0, severe_ppm=0)
        self.assertEqual(qualify.difference(same, same)['worse'], [])
        self.assertEqual(qualify.difference(dict(same, flicker='0.1'), same)['worse'], ['flicker'])

    def test_post_motion_precision_tables(self):
        root = HERE / 'evidence/rw2'
        self.assertEqual(digest(root / 'index.json'),
                         'ac9dd1a9995dcc6567ca83feb13f1957a5d5698b84972f6bd03bd8b4d18c78d4')
        index = json.loads((root / 'index.json').read_text())
        for name, expected in index['assets'].items():
            self.assertEqual(digest(root / name), expected, name)
        self.assertEqual(digest(HERE / 'evidence/world/spatial.json'), index['control']['evidence'])

        def rows(name):
            with (root / (name + '.csv')).open(newline='') as f:
                return list(csv.DictReader(f))

        shots = {r['condition'] for r in rows('coverage') if r['suite'] in ('engine', 'station')}
        self.assertEqual(len(shots), 23)
        for arm in ('precision-zero-accum', 'dlss-rgss', 'fsr4-rgss'):
            values = [r for r in rows('deltas') if r['condition'] in shots and r['reference'] == arm]
            self.assertEqual(len(values), 23)
            self.assertEqual(shots, {r['condition'] for r in values})
            if arm == 'precision-zero-accum':
                self.assertTrue(all(float(r['severe_ppm']) < 0 for r in values))
                self.assertTrue(all(float(r['matched_hf_rmse']) < 0 for r in values))
                self.assertAlmostEqual(sum(float(r['psnr']) for r in values) / 23, 0.37468, places=4)
            else:
                self.assertEqual({r['condition'] for r in values if float(r['psnr']) > 0},
                                 {'station-still', 'turbine-still'})
                self.assertTrue(all(float(r['flicker']) > 0 for r in values))

    def test_post_motion_meter_and_resize_are_separate(self):
        import statistics
        root = HERE / 'evidence/rw2'
        index = json.loads((root / 'index.json').read_text())
        meter = json.loads((root / 'meter.json').read_text())
        self.assertEqual(meter['workers']['trial'], index['fixed'])
        self.assertNotEqual(index['resize']['zero'], index['fixed'])
        self.assertTrue(meter['measure_drift'])
        self.assertEqual(meter['drift_runs'], 0)
        self.assertFalse(meter['attributed'])
        arms = [arm for block in meter['order'] for arm in block]
        self.assertEqual(len(arms), 16)
        for arm, windows in meter['dispatch_us'].items():
            late = [us for k, sample in zip(arms, meter['round_us'], strict=True)
                    if k == arm for us in sample[12:24]]
            self.assertEqual(len(late), 48)
            self.assertAlmostEqual(statistics.median(late), windows['late']['median'])

    def test_r7_public_tables(self):
        root = Path(__file__).resolve().parent / 'evidence/qualification'
        self.assertEqual(digest(root / 'index.json'),
                         '0ad78a9c477cc317f1f9f8575142b7e38fc9d68c2114ea97a263bab2cf36df8d')
        index = json.loads((root / 'index.json').read_text())
        for name, sha in index['files'].items():
            self.assertEqual(digest(root / name), sha, name)
        bounds = json.loads((root / 'bounds.json').read_text())
        self.assertEqual(bounds['worker'], index['workers']['trial'])
        self.assertEqual(bounds['receipt'], index['public_receipt'])
        self.assertIsNone(bounds['clock'])
        self.assertEqual(index['timing_worker'], 'peer')

        def rows(name):
            return csv.DictReader((root / (name + '.csv')).read_text().splitlines())

        totals = {(r['scene'], r['arm'], r['filter']): r for r in rows('rows')}
        checks = 0
        for r in rows('tail'):
            # The profile's 'split' uses vendor calibration. The tail's
            # 'split' uses all-arm calibration, so those cells differ.
            if r['group'] != 'all' or r['fit'] == 'split':
                continue
            fit = 'minimum' if r['fit'] == 'exact' else r['fit']
            for key in ('trial', 'zero', 'dlss', 'fsr4'):
                ref = totals[r['case'], key, fit]['over' + r['threshold'] + '_ppm']
                self.assertAlmostEqual(1e6 * int(r[key]) / int(r['pairs']), float(ref), delta=.06)
                checks += 1
        self.assertEqual(checks, 4 * 2 * 2 * 4)
        for name in ('station-on', 'station-off'):
            for r in rows(name):
                self.assertEqual(r['indexed'], '0' if r['arm'] == 'zero-current' else '1')
                self.assertEqual(r['archived'], '0' if r['arm'] == 'zero-accum' else '1')
        self.assertEqual(sum(r['enhanced'] == '14' and r['condition'].endswith(('/late', '/centered'))
                             for r in rows('coverage')), 6)

    def test_vote_reduction(self):
        row = {str(i): str(int(i in (1, 6, 8, 9, 14, 15))) for i in range(16)}
        row['n'] = '6'
        self.assertEqual(overlap(row), [6, 3, 3, 3, 4, 2, 2, 1, 1, 1])
        row['n'] = '7'
        with self.assertRaisesRegex(ValueError, 'denominator'):
            overlap(row)

    def test_world_pairing(self):
        rows = [[case, 'settled', label, arm, *([val] * len(QUALITY))]
                for label in ('held', 'all') for case in reversed(PRIMARY)
                for arm, val in (('trial', 1), ('zero', 3), ('dlss', 10))]
        samples = list(world_intervals(rows))
        self.assertEqual(len(samples), 12)
        self.assertTrue(all(values[2:] == [-2]*11 for values in samples))

    def test_world_requires_its_exact_spatial_pair(self):
        self.assertIsNone(world_spatial(None))
        with self.assertRaisesRegex(ValueError, 'different spatial control'):
            world_spatial('0' * 64)
        with patch('temporal_bounds.WORLD_SPATIAL', '0' * 64), \
             self.assertRaisesRegex(ValueError, 'different held scene controls'):
            world_spatial(qualify.GRADIENT_PIN)
        for pin in (qualify.GRADIENT_PIN, qualify.PRECISION_PIN):
            controls = world_spatial(pin)
            self.assertEqual(set(controls), set(PRIMARY))
            for expected in controls.values():
                self.assertEqual(set(expected), {'zero-center', 'zero-current'})
                results = {k: {'sha256': v} for k, v in expected.items()}
                results['zero-accum'] = {'sha256': 'trial'}
                with patch('temporal_bounds.world_record', return_value={'results': results}):
                    self.assertEqual(world_check(None, None, None, True, expected), results['zero-accum'])
                    for key in expected:
                        with self.assertRaisesRegex(ValueError, 'spatial control changed'):
                            world_check(None, None, None, True, {**expected, key: 'different'})

    def test_paired_rounds(self):
        row = paired([1, 9, 15, 7], [2, 9, 3, 21])
        self.assertEqual(row['ratios'], [2, 1, .2, 3])
        self.assertEqual(row['median'], 1.5)
        self.assertEqual(row['above_one'], 2)
        self.assertEqual(row['leave_one_out'], [1, 2, 2, 1])
        with self.assertRaisesRegex(ValueError, 'incomplete'):
            paired([1, 2, 3], [1, 2, 3, 4])

    def test_no_timing_is_unknown(self):
        state = {'candidate': {'workers': {'zero': 'fixed'}}, 'timing': None,
                 'timing_omitted': True, 'quality': {}}
        report = summary(state)
        self.assertIsNone(report['balanced_trial_to_baseline'])
        self.assertIsNone(report['vendor_repeats_with_drift'])

    def test_optional_output(self):
        with tempfile.TemporaryDirectory() as path:
            log = Path(path) / 'stderr.txt'
            self.assertIsNone(usage(log, False, 24))
            self.assertIsNone(usage(log, True, 24, temporal=False))
            with self.assertRaisesRegex(ValueError, 'unconfirmed'):
                usage(log, True, 24)
            log.write_text('Grid dispatches or matched responses: 24\n')
            self.assertIsNone(usage(log, False, 24))
            for n in (0, 14, 24):
                log.write_text(f'post_motion=1\npost_motion_sources={n}\n')
                self.assertEqual(usage(log, True, 24), n)
                if n:
                    with self.assertRaisesRegex(ValueError, 'leaked'):
                        usage(log, True, 24, temporal=False)
                else:
                    self.assertIsNone(usage(log, True, 24, temporal=False))
                with self.assertRaisesRegex(ValueError, 'unexpected'):
                    usage(log, False, 24)
            for bad in ('post_motion=1\n', 'post_motion=0\npost_motion_sources=1',
                        'post_motion=1\npost_motion_sources=25', 'post_motion=1\npost_motion_sources=-1',
                        'post_motion=1\npost_motion_sources=2\npost_motion_sources=2'):
                log.write_text(bad)
                with self.assertRaises(ValueError):
                    usage(log, True, 24)

    def test_reported_regressions(self):
        baseline = {'psnr': '31.3', 'flicker': '11.2', 'severe_ppm': '12', 'matched_luma_rmse': '8'}
        result = dict(baseline, psnr='32.4', flicker='11.3', severe_ppm='10')
        self.assertEqual(qualify.difference(result, baseline)['worse'], ['flicker'])
        self.assertEqual(qualify.difference(baseline, result)['worse'], ['psnr', 'severe_ppm'])
        self.assertEqual(qualify.difference(result, result)['worse'], [])
        with self.assertRaisesRegex(ValueError, 'primary'):
            qualify.difference(dict(result, flicker=''), baseline)


if __name__ == '__main__':
    unittest.main()
