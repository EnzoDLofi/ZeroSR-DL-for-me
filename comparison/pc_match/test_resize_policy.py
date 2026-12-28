"""Test active labels, size changes and raw input selection without a renderer."""
import hashlib
from pathlib import Path
import tempfile
import unittest

from clips import RGSS
from resize_policy import Mixed, inactive, locks, switched
from transitions import SCHEDULES


class Policy(unittest.TestCase):
    def test_geometry_runs(self):
        self.assertEqual(list(inactive(SCHEDULES['hold'])), [12, 24, 36])
        self.assertEqual(list(inactive(SCHEDULES['fast'])), list(range(1, 48)))
        self.assertEqual(list(inactive([0]*20)), [])
        # First change holds one. A short stay grows the hold to three.
        # An eight-frame stay returns it to one.
        self.assertEqual(list(inactive([0]*7+[1]*3+[2]*8+[0]*5)), [7, 10, 11, 12, 18])
        self.assertEqual(list(inactive([0]*2+[1]*7+[2]*9)), [2, *range(9, 16)])

    def test_phase_and_inactive(self):
        c = Mixed(64, 64, 128, 128, 6, 30., 'rgss', centered=(1, 4))
        self.assertEqual([c.offset(i) for i in range(c.frames)],
                         [RGSS[0], (0., 0.), RGSS[2], RGSS[3], (0., 0.), RGSS[1]])
        self.assertEqual(locks({'locked_total': [0, 0, 1, 2, 2, 3]}, c.centered, 6),
                         [0, 0, 1, 1, 0, 1])
        for timeline in ([0, 1, 1, 2, 2, 3], [0, 0, 2, 2, 2, 3], [0, 0, 1, 0, 0, 0], [0]):
            with self.assertRaises(ValueError):
                locks({'locked_total': timeline}, c.centered, 6)

    def test_pixels_follow_the_ledger(self):
        c = Mixed(64, 64, 128, 128, 4, 30., 'rgss', centered=(1, 3))
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            hashes = []
            for i, arm in enumerate(('rgss', 'off')):
                images = [bytes([4*i + t]) * (64*64*4) for t in range(4)]
                hashes.append([hashlib.sha256(v).hexdigest() for v in images])
                (root/arm).write_bytes(b''.join(images))
            switched(root, root/'mixed', c, hashes, c.centered)
            self.assertEqual((root/'mixed').read_bytes()[::64*64*4], bytes([0, 5, 2, 7]))
            hashes[1].reverse()
            with self.assertRaisesRegex(ValueError, 'camera time'):
                switched(root, root/'wrong', c, hashes, c.centered)
            (root/'off').write_bytes(b'x')
            with self.assertRaisesRegex(ValueError, 'short source'):
                switched(root, root/'missing', c, hashes, c.centered)


if __name__ == '__main__':
    unittest.main()
