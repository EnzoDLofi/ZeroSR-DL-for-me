#!/usr/bin/env python3
"""Run against a bin directory produced by build.py. No GPU required."""
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import numpy as np

from clips import Clip
from measure import measure

BIN = None


class MetricsTests(unittest.TestCase):
    def setUp(self):
        if BIN is None:
            self.skipTest('run test_measure.py BIN to check the compiled tools')
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.clip = Clip(64, 64, 64, 64, 3, 30, 'off')
        self.target = np.full((3, 64, 64, 4), 64, 'u1')
        self.target[..., 3] = 255
        self.target[0, :32, :32, :3] = 192
        self.target.tofile(self.root / 'truth.rgba')
        rgb = self.target[..., :3].astype('f4') / 255.
        (((rgb+.055)/1.055)**2.4).astype('<f2').tofile(self.root / 'truth.rgb16f')
        cls = np.ones((3, 64, 64), 'u1')
        cls[0, :32, :32] = 4
        cls.tofile(self.root / 'id.bin')
        cls.astype('<u4').tofile(self.root / 'instance.u32')
        np.zeros((*cls.shape, 2), '<f2').tofile(self.root / 'flow.bin')

    def score(self, out, name='output', cut=-1, reset=-1):
        image = self.root / (name + '.rgba')
        out.tofile(image)
        return measure(BIN / 'metrics', self.root, image, self.clip, 1,
                       self.root / (name + '.jsonl'), cut, reset)

    def test_identical(self):
        s = self.score(self.target)['whole']
        self.assertEqual(s['mae'], 0)
        self.assertIsNone(s['psnr'])
        self.assertAlmostEqual(s['detail'], 1.)
        self.assertEqual(s['match_gain'], 1.)
        self.assertEqual(s['matched_luma_rmse'], 0)
        self.assertEqual(s['flicker'], 0)
        self.assertEqual(s['lost_fraction'], 0)
        self.assertLess(s['linear_rmse'], .0002)

    def test_old_silhouette(self):
        out = self.target.copy()
        out[1, :32, :32, :3] = 192
        out[2, :32, :32, :3] = 96
        s = self.score(out)['settled']
        self.assertEqual(s['severe'], 32**2)
        self.assertAlmostEqual(s['mae'], (128+32)/8)
        self.assertEqual(s['worst32'], [1, 128, 0, 0])
        for age, err in enumerate((128, 32)):
            row = s['trail'][age]
            self.assertEqual(row['pixels'], 32**2)
            self.assertAlmostEqual(row['directed_error'], err, places=4)
            self.assertEqual(row['old_color_fraction'], 1.)
        self.assertGreater(s['flicker'], 0)
        for key in ('cut', 'reset'):
            s = self.score(out, key, **{key: 1})['settled']
            self.assertEqual(s['trail'][0]['pixels'], 0)
            self.assertEqual(s['tracked'], 63**2)

    def test_recenter(self):
        clip = Clip(64, 64, 128, 128, 4, 30, 'rgss')
        clip.write(self.root)
        ramp = np.zeros((4, 128, 128, 4), 'u1')
        ramp[..., 0] = (np.arange(128) * 4) % 256
        ramp[..., 1] = ramp[..., 0].transpose(0, 2, 1)
        ramp.tofile(self.root / 'input')
        subprocess.run([BIN / 'recenter', self.root / 'source.txt', self.root / 'input',
                        self.root / 'centered'], check=True)
        result = np.fromfile(self.root / 'centered', 'u1').reshape(ramp.shape)
        for f in range(4):
            x, y = clip.offset(f)
            self.assertEqual(result[f, 12, 14, 0], 4 * (14 + 2*x))
            self.assertEqual(result[f, 12, 14, 1], 4 * (12 + 2*y))


if __name__ == '__main__':
    BIN = Path(sys.argv.pop(1)).resolve()
    unittest.main()
