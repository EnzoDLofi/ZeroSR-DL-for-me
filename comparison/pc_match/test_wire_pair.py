"""Fixed-screen exits, true-geometry histories and color changes stay separate."""
import unittest

import numpy as np
from wire_pair import HEADER, centers, records, trace, verify


def example(width=16, height=12):
    truth = np.full((24, width*height, 4), 100, 'u1')
    ids = np.ones((24, width*height), '<u4')
    kind = np.ones((24, width*height), 'u1')
    flow = np.zeros((24, width*height, 2), '<f2')
    for t in range(24):
        x = 4 + t % 4
        ids[t, x::width] = 13
        kind[t, x::width] = 3
        truth[t, x::width, :3] = 255
        flow[t, x::width, 0] = 3 if t % 4 == 0 else -1
    return truth, flow, ids, kind


def table(totals):
    return {(g, s, a): dict(zip(HEADER[3:], rest, strict=True))
            for g, s, a, *rest in records(totals, ('original', 'test'))}


class Transitions(unittest.TestCase):
    def test_trailing(self):
        data = example()
        original = data[0]
        second = np.roll(original, 1, axis=0)
        counts = trace(*data, (original, second), 16, 12, 'station')
        rows = table(counts)
        edge = rows['screen', 'enter', 'test']
        self.assertEqual(edge['pixels'], 144)
        self.assertEqual(edge['tracked'], 132)
        self.assertEqual(edge['severe'], 144)
        self.assertEqual(edge['flicker'], 0)
        self.assertEqual(edge['pull'], 1)
        left = rows['screen', 'exit1', 'test']
        self.assertEqual(left['pull'], 1)
        self.assertEqual(left['rgb'], 155)
        self.assertEqual(left['chroma'], 0)
        self.assertEqual(left['tracked'], 0)
        self.assertIsNone(left['flicker'])
        next_one = rows['screen', 'exit2', 'test']
        self.assertEqual(next_one['severe'], 0)
        self.assertEqual(next_one['entered16'], 132)
        self.assertEqual(next_one['flicker'], 155)
        clean = rows['screen', 'exit3', 'test']
        self.assertEqual(clean['update'], 0)
        self.assertEqual(clean['flicker'], 0)

    def test_chroma(self):
        truth, flow, ids, kind = example()
        truth.fill(100)
        second = truth.copy()
        second[..., 0] += 80
        second[..., 2] -= 80
        pair = ('original', 'test')
        totals = trace(truth, flow, ids, kind, (truth, second), 16, 12, 'station')
        rows = table(totals)
        second = rows['total', 'fixture', 'test']
        self.assertEqual(second['grey'], 0)
        self.assertAlmostEqual(second['chroma'], (2*80**2/3)**.5)
        self.assertAlmostEqual(second['luma'], (.299-.114)*80, places=4)
        self.assertIsNone(second['pull'])
        expected = [dict(rows['total', 'fixture', name], arm=name, region='rail') for name in pair]
        verify(totals, pair, 'station', expected)
        expected[1]['severe'] += 1
        with self.assertRaisesRegex(ValueError, 'severe'):
            verify(totals, pair, 'station', expected)

    def test_switch(self):
        ids = np.array([[508, 1, 2, 508, 508], [508, 1, 2, 1, 508],
                        [508, 1, 516, 1, 1], [509, 510, 1, 1, 1]])
        i, screen, lag = centers(ids >= 508, ids, 3)
        self.assertEqual(i.tolist(), [0, 1, 2, 3, 4])
        self.assertEqual(screen.tolist(), [1, 2, 3, 5, 4])
        self.assertEqual(lag.tolist(), [1, 1, 1, 3, 2])


if __name__ == '__main__':
    unittest.main()
