"""Controlled phase, motion, contrast and transition fixtures. No renderer or GPU access."""
import json
import math
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / 'longshot'))
from clips import RGSS, Clip
from compare import evaluate
from engine_split import verify
from field import Field
from instrument import digest
from motion_suite import edges
from pilot_tail import coefficient, collect as overlap, votes
from split import frozen, measure, targets, verify_regions


class EdgeBins(unittest.TestCase):
    def test_cell_stride_and_motion(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary).resolve() / 'state'
            # 66x64 input is 33x32 cells and 5x4 tiles.
            clip = Clip(66, 64, 99, 96, 24, 60, 'rgss')
            data = np.zeros((24, 5*4*32+33*32*12), 'u1')
            planes = data[:, 5*4*32:].reshape(24, 3, 32, 33, 4)
            planes[:, 0, 1, 1].view('<f2')[:, 0] = -3
            planes[:, 1, 1, 1, 3] = 1
            data.tofile(path)
            field = Field(path, clip)
            x = np.array([2, 3])
            y = np.array([3, 3])
            samples = x, y, None, np.array([-3., -3.]), np.zeros(2)
            for t in range(16, 24):
                groups = field.masks(t, samples, np.array([12., 24.]))
                np.testing.assert_array_equal(groups['flow-off'], [True, False])
                np.testing.assert_array_equal(groups['edge-error/under-0.25'], [False, True])
            self.assertEqual(field.summary()['median'], 1.5)
            self.assertEqual(field.summary()['moving_edge_count'], 16)
            self.assertEqual(field.summary()['over_1'], 8)

    def test_smoothing_precision(self):
        self.assertEqual(coefficient(.1819400787353516), 95389 / (1 << 19))
        with self.assertRaisesRegex(ValueError, 'smoothing'):
            coefficient(.18194)

    def test_severe_overlap(self):
        values = {'trial': np.array([16, 15, 16, 32]), 'zero': np.array([11, 12, 16, 32]),
                  'dlss': np.array([10, 16, 16, 32]), 'fsr4': np.array([11, 16, 16, 32])}
        np.testing.assert_array_equal(votes(values, 16), [1, 6, 15, 15])
        np.testing.assert_array_equal(votes(values, 32), [0, 0, 0, 15])

    def test_anchor_and_history(self):
        relieved = [8, 3, 1, 2, 0, 1, 0, 1, 0, 13., 11.]
        worse = [5, 1, 2, 0, 1, 0, 1, 0, 1, 5., 8.]
        raw = {'regions': {'joint': {'1': relieved, '23': worse, '9': worse, '16': relieved}}}
        data = {'arms': {'zero': {}, 'trial': {'raw': raw, 'exact': raw}}}
        by = {v[4]: v for v in edges('test', data, 'minimum')}
        self.assertTrue(all(v[3] == 'exact' for v in by.values()))
        self.assertEqual(by['all'][5:10], [26, 8, 6, 4, 2])
        self.assertEqual(by['edge-8'][5:10], [13, 4, 3, 2, 1])
        self.assertEqual(by['edge-8-fast'][5:12], worse[:7])
        self.assertEqual(by['edge-8-interior'][5:12], relieved[:7])
        self.assertEqual(by['edge-8-boundary'][5:12], worse[:7])
        self.assertEqual(by['edge-short'][5], 5)
        self.assertEqual(by['low-contrast'][5], 8)
        raw['regions']['joint']['32'] = worse
        with self.assertRaisesRegex(ValueError, 'invalid edge'):
            list(edges('test', data, 'vendor'))


def fixtures(folder):
    # Exact travel of 3 output pixels to the right, no motion uncertainty.
    clip = Clip(64, 64, 96, 96, 24, 60, 'rgss')
    with (folder / 'source.txt').open('x') as src:
        print('ZERO_PC_2 64 64 96 96 24 60', file=src)
        for t in range(24):
            print(t, *RGSS[t % 4], int(t == 0), .05, 500, 1.2, file=src)
    motion = np.zeros((24, 64, 64, 2), '<f2')
    motion[:, :, :, 0] = -2
    motion.tofile(folder / 'motion.rg16f')
    np.full((24, 64, 64), .5, '<f4').tofile(folder / 'depth.r32f')
    x = np.arange(96)[None, :] - 3*np.arange(24)[:, None]
    j = np.tile(np.array(RGSS)[:, 0], 6)[:, None] * 1.5
    pulse = np.tile([0, 25, 0, -25], 6)[:, None]

    def wave(u):
        return np.rint(126 + 60*np.sin(u * 2*math.pi/24))

    arms = {'zero': wave(x), 'phase': wave(x)+pulse, 'shift': wave(x-j),
            'steady': np.full_like(x, 127), 'dlss': wave(x), 'fsr4': wave(x)}
    files = {}
    for name, gray in arms.items():
        path = folder / (name + '.rgba')
        image = np.empty((24, 96, 96, 4), 'u1')
        image[:, :, :, :3] = gray[:, None, :, None]
        image[:, :, :, 3] = 255
        image.tofile(path)
        files[name] = path
    (folder / 'active.rgba').write_bytes(files['zero'].read_bytes())
    return clip, files


class SplitTests(unittest.TestCase):
    def test_trial_only_pulse(self):
        with tempfile.TemporaryDirectory() as temporary:
            folder = Path(temporary).resolve()
            clip, paths = fixtures(folder)
            np.zeros((24, 64, 64, 4), 'u1').tofile(folder / 'in.rgba')
            images = {'zero': paths['zero'], 'trial': paths['phase'], 'dlss': paths['dlss'],
                      'fsr4': paths['fsr4'], 'center': paths['zero']}
            metrics = evaluate(clip, folder, images, folder)
            reference = frozen(folder, tuple(images), metrics)
            inputs = {k: {'rgba_sha256': digest(v)} for k, v in images.items()}
            report = measure(folder, folder, images['zero'], images, reference, inputs, 'fixture', minimum=True)
            totals = overlap(folder, images, clip, report, folder)
            for mode in ('raw', 'split', 'exact'):
                n = report['arms']['trial'][mode]['late']['n']
                self.assertEqual(totals[mode, 16, 'all'][1], n)
                self.assertEqual(totals[mode, 32, 'all'][0], n)
                self.assertEqual(totals[mode, 16, 'speed/3-5'][1], n)
                self.assertEqual(totals[mode, 16, 'color/quiet'][1], n)

    def test_known_periodic_error(self):
        with tempfile.TemporaryDirectory() as temporary:
            folder = Path(temporary).resolve()
            clip, images = fixtures(folder)
            metrics = evaluate(clip, folder, images, folder)
            reference = frozen(folder, tuple(images), metrics)
            inputs = {k: {'rgba_sha256': digest(v)} for k, v in images.items()}
            report = measure(folder, folder, images['zero'], images, reference, inputs, 'fixture')
            result = report['arms']
            self.assertEqual(result['zero']['raw']['late']['change'], 0)
            self.assertAlmostEqual(result['phase']['raw']['late']['change'], 25, places=4)
            self.assertAlmostEqual(result['phase']['raw']['late']['over16_ppm'], 1e6)
            track = result['phase']['raw']['trajectory']
            self.assertEqual(track['phase_range16'], track['tracks'])
            self.assertAlmostEqual(track['four_rms'], 25/math.sqrt(2), places=4)
            self.assertAlmostEqual(track['lag4_rms'], 0)
            self.assertAlmostEqual(track['alternating_rms'], 0, places=4)
            self.assertAlmostEqual(result['shift']['raw']['late']['jitter_slope'], 1, delta=.05)
            self.assertFalse(result['steady']['exact']['matched'])
            data = result['phase']['raw']
            regions = data['regions']
            self.assertEqual(regions['all']['0'][4], data['late']['n'])
            self.assertEqual(regions['all']['0'][8], 0)
            self.assertEqual(list(regions['speed']), ['4'])
            regions['edge'][next(iter(regions['edge']))][4] -= 1
            with self.assertRaisesRegex(ValueError, 'unbalanced'):
                verify_regions(regions, data['cluster'], result['zero']['raw']['late'], data['late'])
            with (folder / 'consistency.csv').open('a') as stream:
                stream.write('stale')
            with self.assertRaisesRegex(ValueError, 'mismatched reference'):
                frozen(folder, tuple(images), metrics)

    def test_truth_motion_and_identity(self):
        with tempfile.TemporaryDirectory() as temporary:
            folder = Path(temporary).resolve()
            clip, images = fixtures(folder)
            # Treat the 25-code pulse as intentional lighting. The true display
            # now changes over time but its reconstruction error stays zero.
            (folder / 'source.txt').unlink()
            clip.write(folder)
            (folder / 'truth.rgba').write_bytes(images['phase'].read_bytes())
            movement = np.zeros((24, 96, 96, 2), '<f2')
            movement[:, :, :, 0] = -3
            movement.tofile(folder / 'flow.bin')
            ids = np.ones((24, 96, 96), '<u4')
            ids[:, :, 50:] = 2
            ids.tofile(folder / 'instance.u32')
            np.zeros(ids.shape, 'u1').tofile(folder / 'id.bin')
            reference, current = verify(folder, clip, images)
            self.assertAlmostEqual(current['phase']['id_changed']['mae'], 0)
            self.assertGreater(current['phase']['id_changed']['n'], 0)
            self.assertGreater(current['phase']['outside']['n'], 0)
            self.assertEqual(current['phase']['mixed']['n'], 0)
            inputs = {k: {'rgba_sha256': digest(v)} for k, v in images.items()}
            report = measure(folder, folder, images['zero'], images, reference, inputs, 'test', cycles=True)
            self.assertEqual(report['truth'], digest(images['phase']))
            exact = report['arms']['phase']['raw']
            self.assertEqual(exact['late']['change'], 0)
            self.assertEqual(exact['trajectory']['four_rms'], 0)
            stale = report['arms']['zero']['raw']
            self.assertAlmostEqual(stale['late']['change'], 25, places=4)
            self.assertAlmostEqual(stale['trajectory']['four_rms'], 25/math.sqrt(2), places=4)

    def test_cohort_target(self):
        ref = {(arm, t): (10, 40., 10.*gradient, 2) for arm, gradient in
               [('zero', 4.), ('dlss', 3.), ('fsr4', 3.5), ('trial', 2.25)] for t in range(8, 24)}
        self.assertEqual(targets(ref), {'split': 3., 'exact': 3.})
        self.assertEqual(targets(ref, ('zero', 'trial', 'dlss', 'fsr4')), {'split': 2.25, 'exact': 2.25})

    def test_controller_motion_receipt(self):
        path = HERE / 'evidence/longshot/motion-suite.json'
        self.assertEqual(digest(path), '6bdf4e177f8c5a4f6d49c974c2071674db82a0581fb82db22bcbce41c2540301')
        self.assertNotIn('/', path.read_text())
        data = json.loads(path.read_text())
        self.assertEqual([len(data[k]) for k in ('rows', 'footprints', 'profiles')], [129, 120, 36])
        self.assertEqual(data['shots']['pilot']['receipt_sha256'], digest(path.with_name('pilot.json')))
        captures = json.loads((HERE / 'evidence/turbine/provenance.json').read_text())['captures']
        rows = {(scene, arm, mode): values for scene, arm, mode, *values in data['rows']}
        self.assertEqual(len(rows), len(data['rows']))
        for scene, original in captures.items():
            shot = data['shots'][scene]
            self.assertEqual(shot['receipt_sha256'], original['report_sha256'])
            self.assertEqual(shot['truth'], original['reference']['truth.rgba'])
            for arm in shot['inputs']:
                minimum = rows[scene, arm, 'minimum']
                self.assertAlmostEqual(minimum[1], shot['minimum']['exact'], delta=.0001)
        self.assertLess(rows['pilot', 'ft6', 'exact'][3], rows['pilot', 'zero', 'exact'][3])
        self.assertGreater(rows['turbine-walk', 'ft6', 'minimum'][3],
                           rows['turbine-walk', 'zero', 'minimum'][3])

    def test_numeric_receipt(self):
        path = HERE / 'evidence/longshot/split.json'
        self.assertEqual(digest(path), 'cc3736cda41182d9e3ae9617bbad7c0b4b6849225fdf426bd23336447c179dc5')
        self.assertNotIn('/', path.read_text())
        data = json.loads(path.read_text())
        self.assertEqual(data['receipt_sha256'], digest(path.with_name('pilot.json')))
        rows = {(k, m): v for k, m, *v in data['rows']}
        self.assertEqual(len(rows), 30)
        self.assertTrue(all(abs(v[2]-data['targets']['exact']) < .0001
                            for (_, mode), v in rows.items() if mode == 'exact'))
        self.assertEqual(data['tracks'], 562366)
        self.assertEqual(rows['fx4', 'exact'][-1], 2160)
        bins = {}
        for group, key, *row in data['bins']:
            bins.setdefault(group, {})[str(key)] = row

        def late(name):
            _, change, _, ppm, *_ = rows[name, 'exact']
            return {'n': 5606849, 'change': change, 'over16_ppm': ppm}

        verify_regions(bins, data['cluster'], late('zero'), late('fx4'))
        self.assertEqual(bins['all']['0'][2]-bins['all']['0'][1], 8255)

    def test_deterministic_fixture(self):
        with tempfile.TemporaryDirectory() as temporary:
            folder = Path(temporary)
            clip, files = fixtures(folder)
            self.assertEqual(clip.frames, 24)
            self.assertEqual(len({digest(p) for p in files.values()}), 4)
            self.assertEqual((folder / 'motion.rg16f').stat().st_size, 24*64*64*4)


if __name__ == '__main__':
    unittest.main()
