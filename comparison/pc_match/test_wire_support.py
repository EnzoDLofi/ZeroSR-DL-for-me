"""Coverage is an oracle bound on candidate choice. Empty or duplicated windows add no votes."""
import unittest

import numpy as np
from clips import Clip
from test_wire_pair import example
from wire_modes import frame_peaks, neighborhoods, peaks
from wire_samples import sample
from wire_support import nearest, stages, support
from wire_tiles import layout, locked


class Vectors(unittest.TestCase):
    def test_planes_and_units(self):
        clip = Clip(1600, 900, 1920, 1080, 24, 30., 'rgss')
        raw = np.zeros((24, 2*33), 'u1')
        with self.assertRaises(ValueError):
            layout(raw, clip)
        p = np.zeros((4, 2, 3, 4), '<f2')
        p[..., 0], p[..., 2] = 1, 2
        vectors = stages(p, (1920, 1080, 1600, 900))
        for kind, k in (('smooth', 1), ('fine', 1), ('coarse', 2.4), ('near', 4.8), ('pick', 2.4)):
            self.assertAlmostEqual(float(vectors[kind][0, 1, 0]), k, places=5)
        rows = [f'{t} {t % 4} 0 1 190 0 0 2' for t in range(24)]
        locked(rows)
        rows[11] = '11 3 0 1 190 0 1 2'
        with self.assertRaisesRegex(ValueError, 'rotation'):
            locked(rows)

    def test_missing_selected(self):
        data = example()
        outputs = [data[0], np.roll(data[0], 1, axis=0)]
        f = np.zeros((13, 6, 8, 2), '<f2')
        g = np.zeros((13, 4, 1, 1, 4), '<f2')
        g[:, 3, ..., 0] = -1
        rows = list(support(('station', (16, 12, 16, 12), *data, outputs, f, g)))
        found = next(r for r in rows if r[:5] == ['all', 'fine', 4, 144, .5])
        self.assertEqual(found[5:10], [108, .75, 108, 36, 0])
        tile = np.empty((4, 4, 2), 'f4')
        tile.fill(10)
        tile[0, 0] = [-1, 0]
        support4 = dict(nearest(tile, np.array([[-1, 0]]), np.array([1]), np.array([1])))
        self.assertGreater(support4[4][0, 0], 0)
        self.assertEqual(support4[16][0, 0], 0)

    def test_separate_modes(self):
        raw = np.zeros((4, 4, 4), 'f4')
        raw[:, 0, 0] = 8
        raw[0, 0, 0] = 9
        _, valid, _ = neighborhoods(np.array([-1]), np.array([-1]), raw)
        self.assertEqual(valid.sum(), 4)
        weights = np.ones(16, 'f4')
        weights[::4] = 5
        p = raw[..., :2].reshape(16, 2)
        for ranked in (peaks(p[None], weights[None]), frame_peaks(p, weights)):
            a, b, c = ranked
            self.assertAlmostEqual(a[0][0, 0], 8.25)
            self.assertEqual([v[1][0] for v in (a, b, c)], [4, 12, 0])
            self.assertAlmostEqual(sum(v[2][0] for v in (a, b, c)), 1)

    def test_tap(self):
        point = (np.array([[.5, .5]]) - (-.125, -.375))*1.2
        levels = np.array([[.05/2.7]], 'f4')
        self.assertTrue(sample('station', 0, point, levels, None)[0][0])
        levels.fill(1)
        self.assertFalse(sample('station', 0, point, levels, None)[0][0])


if __name__ == '__main__':
    unittest.main()
