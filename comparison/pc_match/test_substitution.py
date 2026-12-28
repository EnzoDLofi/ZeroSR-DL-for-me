"""Check private diagnostic isolation, flags and comparison controls without a GPU."""
import csv
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / 'longshot'))
from diagnostic_build import edit
from depth_guard import location, masks, rejected
from instrument import digest
from substitution import CORE, GATES, MODES, POST, channels, controls, launch, prefix


class Substitution(unittest.TestCase):
    def test_registered_study(self):
        root = HERE / 'evidence/substitution'
        path = root / 'index.json'
        self.assertEqual(digest(path), '45d20c89535acabf8044f1467ddd25b20f37e2773194617fc10a158843b015e1')
        record = json.loads(path.read_text())
        original = json.loads((HERE / 'evidence/qualification/index.json').read_text())
        self.assertEqual(record['provenance']['control'], original['workers']['trial'])
        self.assertEqual(record['public_receipt'], original['public_receipt'])
        self.assertEqual(record['modes'], MODES)
        self.assertEqual(set(record['cases']), {'turbine-pan', 'turbine-walk', 'turbine-still'})
        for file, sha in record['tables'].items():
            self.assertEqual(digest(root / file), sha)
        for name, trial in record['controls'].items():
            arms = trial['sha256']
            controls(arms, name != 'turbine-still')
            self.assertEqual(set(arms), {'dlss', 'fsr4', 'control', *MODES})
            self.assertLessEqual(trial['dormant'][4], 1)
        checks = record['validation']['turbine-pan']
        self.assertEqual(set(checks), {'off', 'both', 'render-depth'})
        for mode, sha in checks.items():
            self.assertEqual(sha, record['controls']['turbine-pan']['sha256'][mode])

        def indexed(key, name):
            rows = csv.DictReader((root / name).read_text().splitlines())
            return {(r['scene'], r['arm'], r[key]): r for r in rows}

        geometry = indexed('mask', 'geometry.csv')
        motion = indexed('fit', 'motion.csv')
        quality = indexed('class', 'quality.csv')
        baseline = indexed_reference()
        for scene in record['cases']:
            for arm in ('dlss', 'fsr4'):
                for metric in ('psnr', 'flicker', 'lost_fraction'):
                    self.assertEqual(quality[scene, arm, 'all'][metric], baseline[scene, arm][metric])
            for arm in ('off', 'dlss', 'fsr4', *CORE):
                row = motion[scene, arm, 'raw']
                pure, mixed = (geometry[scene, arm, group] for group in ('pure', 'mixed'))
                self.assertEqual(int(row['pairs']), int(pure['n']) + int(mixed['n']))
                total = sum(int(r['n'])*float(r['residual16_ppm'] or 0) for r in (pure, mixed))
                self.assertAlmostEqual(float(row['over16_ppm']), total / int(row['pairs']), delta=.1)
                self.assertAlmostEqual(float(motion[scene, arm, 'exact']['gradient']),
                                       float(motion[scene, 'off', 'exact']['gradient']), delta=.0001)

    def test_projection_counts(self):
        path = HERE / 'evidence/substitution/visibility.csv'
        self.assertEqual(digest(path), 'bbe1e87a683312db8deccaedf3bece78afd0ff7a446cfcb7e37a015fa298e45a')
        rows = list(csv.DictReader(path.read_text().splitlines()))
        self.assertEqual(len(rows), (3 + 3 + 2) * 5 * 4)
        by_motion = {}
        for row in rows:
            key = row['scene'], row['motion'], row['threshold']
            count, rejected_count = int(row['count']), int(row['rejected'])
            self.assertTrue(0 <= rejected_count <= count)
            if count:
                self.assertAlmostEqual(float(row['fraction']), rejected_count / count, delta=1e-7)
            else:
                self.assertEqual(row['fraction'], '')
            by_motion.setdefault(key, {})[row['mask']] = count, rejected_count
        for groups in by_motion.values():
            self.assertEqual(sum(groups[k][0] for k in ('same', 'changed', 'outside')), 1152*648*12)
            self.assertLessEqual(groups['revealed'][1], groups['changed'][1])

    def test_depth_and_sample_convention(self):
        a = np.array([0, 1, 1, 1, 1], dtype='f')
        b = np.array([0, .875, .8751, .8749, 0], dtype='f')
        expected = [False, False, False, True, True]
        np.testing.assert_array_equal(rejected(a, b, .125), expected)
        np.testing.assert_array_equal(rejected(b, a, .125), expected)
        clip = SimpleNamespace(iw=4, ih=4, ow=6, oh=6)
        self.assertEqual(location(clip, 0, np.float32(1), np.float32(1)), (0, 0))
        self.assertEqual(location(clip, 1, np.float32(1), np.float32(1)), (0, 1))
        self.assertEqual(location(clip, 1, np.float32(-7), np.float32(20)), (3, 0))

    def test_reveals_use_previous_identity_and_contrast(self):
        classes = np.ones((2, 4, 4), dtype='u1')
        classes[0, 0, :2] = 3
        ids = np.zeros_like(classes)
        ids[0, 0, 2] = 1
        y = np.arange(4, dtype='f')[:, None]
        x = y.T
        flow = np.zeros((4, 4, 2), dtype='f')
        truth = np.zeros((2, 4, 4, 4), dtype='u1')
        truth[0, 0, 0, :3] = 255
        regions = masks(x, y, flow, classes, ids, truth, 1)
        self.assertEqual({k: np.count_nonzero(v) for k, v in regions.items()},
                         {'revealed': 1, 'same': 6, 'outside': 7, 'changed': 3})
        self.assertTrue(regions['revealed'][0, 0])
        flow[1, 0] = [0, -1]
        self.assertTrue(masks(x, y, flow, classes, ids, truth, 1)['revealed'][1, 0])

    def test_channels(self):
        self.assertEqual(len(MODES), len(set(MODES.values())))
        for mode in ('off', 'dormant', 'zero-motion', *POST):
            self.assertEqual(channels(mode), [])
        for mode in ('motion', 'opposite', 'flat', 'block8-quarter', 'donors', 'sampling', *GATES):
            self.assertEqual(channels(mode), ['flow.bin'])
        self.assertEqual(channels('depth'), ['depth.r32f'])
        self.assertEqual(channels('render'), ['motion.rg16f'])
        self.assertEqual(channels('both'), ['flow.bin', 'depth.r32f'])
        self.assertEqual(channels('render-depth'), ['motion.rg16f', 'depth.r32f'])
        with self.assertRaises(KeyError):
            channels('unknown')

    def test_quantization(self):
        for block in (2, 4, 8):
            for suffix, expected in (('', 0), ('-quarter', 1)):
                flags = MODES['block' + str(block) + suffix]
                self.assertEqual(1 << ((flags >> 11) & 3), block)
                self.assertEqual((flags >> 9) & 3, expected)
        for name, step in (('quarter', .25), ('half', .5), ('whole', 1)):
            self.assertEqual(1 / (8 >> ((MODES[name] >> 9) & 3)), step)

    @patch('substitution.subprocess.run')
    @patch('substitution.command', side_effect=lambda out, args: ['/usr/bin/bwrap', '--', '/worker'])
    def test_probe_mounts(self, command, run):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            worker = root / 'probe'
            args = [root / 'zero', root / 'in.rgba', root / 'ledger.txt']
            for file in (worker, *args, root / 'flow.bin', root / 'depth.r32f', root / 'motion.rg16f'):
                file.touch()
            for mode in MODES:
                launch(worker, root / (mode + '-result'), args, root, mode)
                self.assertEqual(command.call_args.args[1][0], worker)
                spec = run.call_args.args[0]
                self.assertEqual([str(n) for n in spec if str(n).startswith('/probe/')],
                                 ['/probe/' + n for n in channels(mode)])
                self.assertEqual(spec.count('--ro-bind'), len(channels(mode)))
                self.assertNotIn('--bind', spec)
                self.assertNotIn('truth', str(spec))
                self.assertEqual(spec[-2:], ['--', '/worker'])
            with self.assertRaisesRegex(ValueError, 'wrong diagnostic worker'):
                launch(root / 'zero', root / 'forbidden', args, root, 'motion')
            self.assertFalse((root / 'forbidden').exists())

    def test_changed_controls(self):
        arms = dict(MODES, control=0, flat=MODES['motion'])
        controls(arms, True)
        for field, value in (('off', 4), ('flat', -1), ('opposite', arms['motion']),
                             ('zero-motion', arms['off']), ('render-depth', arms['both'])):
            with self.assertRaises(ValueError):
                controls(dict(arms, **{field: value}), True)
        controls(dict(arms, opposite=arms['motion']), False)

    def test_strict_anchors_and_startup(self):
        self.assertEqual(edit('abc', 'b', '!'), 'a!c')
        for changed in ('absent', 'abcabc'):
            with self.assertRaises(ValueError):
                edit(changed, 'abc', '!')
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'image'
            clip = SimpleNamespace(ow=1, oh=1, frames=24)
            path.write_bytes(bytes(96))
            original = prefix(path, clip)
            path.write_bytes(bytes(40) + b'x' * 56)
            self.assertEqual(prefix(path, clip), original)
            path.write_bytes(bytes(39) + b'x' * 57)
            self.assertNotEqual(prefix(path, clip), original)
            path.write_bytes(bytes(39))
            with self.assertRaisesRegex(ValueError, 'short startup'):
                prefix(path, clip)


def indexed_reference():
    path = HERE / 'evidence/turbine/quality.csv'
    return {(r['case'], r['arm'].removesuffix('-rgss')): r for r in csv.DictReader(path.read_text().splitlines())
            if r['arm'] in ('dlss-rgss', 'fsr4-rgss')}


if __name__ == '__main__':
    unittest.main()
