"""Camera grouping, enumeration and validation without vendor binaries."""
from itertools import product
from pathlib import Path
import unittest

import numpy as np

from camera_delta import CAMERAS, CASES, CONTROLS, FIELDS, TURBINE, interval, paths, studies, summarize, weights
from summarize import ci6

HERE = Path(__file__).resolve().parent / 'evidence'


class Cameras(unittest.TestCase):
    def test_multiplicity_and_interpolation(self):
        # With a tied column and a skewed column, the unique combinations
        # would give the wrong interval without multinomial weighting.
        values = [[-1, 5], [-1, 0], [2, 100], [3, -1]]
        exact = np.asarray(list(product(values, repeat=4))).mean(axis=1)
        np.testing.assert_allclose(interval(values), np.percentile(exact, [2.5, 97.5], axis=0).T)
        x = [-.14, .17, .12, .6, -.33, -.21]
        np.testing.assert_allclose(interval([[k] for k in x])[0], ci6(x))
        counts, mult = weights(9)
        self.assertEqual(counts.shape, (24310, 9))
        self.assertEqual(mult.sum(), 387420489)
        self.assertTrue((counts.sum(axis=1) == 9).all())

    def test_pan_is_one_vote(self):
        data = {k: [0.] * len(FIELDS) for k in (*CASES, *TURBINE)}
        for k in CONTROLS:
            data[k] = [15.] * len(FIELDS)
        self.assertFalse(paths(data, False).any())
        grouped = paths(data, True)
        self.assertEqual(grouped.shape, (9, 6))
        self.assertEqual(grouped.sum(axis=0).tolist(), [14.] * len(FIELDS))
        self.assertEqual(grouped[CAMERAS.index('station-pan')].tolist(), [14.] * len(FIELDS))
        self.assertEqual([row[-1] for row in summarize(grouped)], [1, 0, 0, 0, 0, 0])
        data['station-pan'][3] = float('nan')
        with self.assertRaisesRegex(ValueError, 'invalid camera'):
            paths(data, False)
        data.pop('station-pan')
        with self.assertRaisesRegex(ValueError, 'camera list'):
            paths(data, True)

    def test_frozen_primary_estimates(self):
        trials = studies(HERE/'rw2', HERE/'ac', HERE/'ab')
        expected = {
            'base': (0.05723889, -0.07752177, 8),
            'peer': (0.00883556, -0.04288988, 6),
            'dlss-rgss': (-1.15808, 3.20398809, 2),
            'fsr4-rgss': (-1.44025444, 3.15767922, 2),
        }
        for name, (psnr, flicker, better) in expected.items():
            a, b, *_ = summarize(paths(trials[name], False))
            self.assertAlmostEqual(a[1], psnr)
            self.assertAlmostEqual(b[1], flicker)
            self.assertEqual(a[-1], better)
        with self.assertRaisesRegex(ValueError, 'distinct'):
            studies(HERE/'rw2', HERE/'ac', HERE/'ac')


if __name__ == '__main__':
    unittest.main()
