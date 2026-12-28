"""Synthetic visibility, low-resolution detector and aggregate support checks."""
import json
import sys
import unittest
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / 'longshot'))
from instrument import digest
from support import GROUPS, smooth, source_proxy, support, thickness


class FootprintTests(unittest.TestCase):
    def test_actual_overlap_and_boundary(self):
        labels = np.array([[9, 17], [9, 17]], dtype='u4')
        x = np.array([0., .25, .5, .75, 0., 1.1])
        ids = np.array([9, 9, 9, 9, 17, 17])
        result = support(labels, x, np.full_like(x, .5), ids)
        np.testing.assert_array_equal(result, [3, 2, 2, 1, 0, 4])

    def test_thin_centers(self):
        labels = np.ones((12, 18), 'i')
        labels[:, 4] = 2
        labels[:, 10:13] = 3
        expected = [0, 1, 3, 1, 2, 0]
        for x, y in ((labels, False), (labels.T, True)):
            result = thickness(x)
            if y:
                result = result.T
            self.assertEqual(result[6, [1, 3, 4, 5, 11, 16]].tolist(), expected)

    def test_color_only_ridges(self):
        values = np.array([100, 100, 100, 110, 100, 100, 140, 100, 100, 100], 'u1')
        video = np.broadcast_to(values[None, :, None], (4, len(values), 4))
        result = source_proxy(video, np.array([1., 2., 3., 6., 7.]), np.ones(5))
        np.testing.assert_array_equal(result, [0, 1, 2, 3, 1])
        peak = np.zeros((7, 7), dtype='f')
        peak[3, 3] = 1.
        self.assertAlmostEqual(smooth(peak).sum(), 1.)
        self.assertAlmostEqual(smooth(peak)[3, 3], 36/256)

    def test_verified_footprints(self):
        path = HERE / 'evidence/longshot/footprints.json'
        self.assertEqual(digest(path), '4d47adaa6eb894c64faa657a7afb67c67769c006e9a0148659bf7182f525d137')
        self.assertNotIn('/', path.read_text())
        data = json.loads(path.read_text())
        official = json.loads((HERE / 'evidence/turbine/provenance.json').read_text())['captures']
        self.assertEqual(data['engine_sha256'], official['turbine-walk']['engine']['index_sha256'])
        self.assertEqual(data['input_index_sha256'], 'f43b0c27b38119edc6b3e35cee46224fa314e379925f39bcbe441b26dc470aad')
        self.assertEqual(sum(r[1] for r in data['proxy_shape']), 5953980)
        groups = {}
        for name, group, key, *rest in data['rows']:
            groups.setdefault((name, group), {})[key] = rest
        for name, score in data['scores'].items():
            for group in GROUPS:
                rows = groups[name, group]
                self.assertEqual(sum(r[0] for r in rows.values()), 5953980)
                self.assertEqual(sum(r[1] for r in rows.values()), 5517947)
                self.assertAlmostEqual(sum(r[5] for r in rows.values())*1e6/5517947,
                                       score['exact']['over16_ppm'])
                for key, r in rows.items():
                    self.assertEqual(r[5]-groups['zero', group][key][5], r[7]-r[8])
        self.assertEqual(groups['zero', 'input'][0][0], 6132)
        self.assertEqual(groups['zero', 'projection'][3][0], 235213)


if __name__ == '__main__':
    unittest.main()
