"""Verify motion maps, activation ranges and independent support reconciliation."""
import unittest

import numpy as np
from clips import Clip
from test_wire_pair import example
from wire_motion import check, records, trace, velocity
from wire_pair import HEADER
from wire_pair import records as pairs
from wire_pair import trace as pair_trace
from wire_state import layout


class Motion(unittest.TestCase):
    def test_state_planes(self):
        clip = Clip(67, 69, 1920, 1080, 24, 30., 'rgss')
        raw = np.zeros((24, 5*5*32 + 34*35*12), 'u1')
        half = raw[:, 5*5*32:].reshape(24, 3, 35, 34, 4)
        half[3, 0, 6, 8].view('<f2')[:] = [2.5, -3.25]
        half[8, 1, 2, 1, 3] = 127
        flow, box = layout(raw, clip)
        self.assertEqual(tuple(flow[3, 6, 8]), (2.5, -3.25))
        self.assertEqual(box[8, 2, 1, 3], 127)
        self.assertEqual(velocity(np.array([[.5, 0.], [1.5, 0.], [2., 0.], [4., 0.]])).tolist(), [0, 1, 2, 3])
        with self.assertRaises(ValueError):
            layout(raw[:-1], clip)

    def test_independent_pair(self):
        data = example()
        methods = [data[0], np.roll(data[0], 1, axis=0)]
        obs = [(np.zeros((13, 6, 8, 2), '<f2'), np.ones((13, 6, 8, 4), 'u1'))]*2
        rows = list(records(trace('station', (16, 12, 16, 12), *data, methods, obs)))
        labels = ('old', 'new')
        original = [dict(zip(HEADER, row, strict=True))
                    for row in pairs(pair_trace(*data, methods, 16, 12, 'station'), labels)]
        check(rows, original, labels)
        change = next(row for row in rows if row[:2] == ['total', 'fixture'])
        self.assertEqual(change[2:6], [144, 132, 144, 144])
        change[5] -= 1
        with self.assertRaisesRegex(ValueError, 'tail'):
            check(rows, original, labels)


if __name__ == '__main__':
    unittest.main()
