"""Signal and geometry controls for the complete-track phase diagnostic."""
import math
from pathlib import Path
from types import SimpleNamespace
import sys
import tempfile
import unittest

import numpy as np

from build import digest
from clips import load_build
from phase import measure, scores
from run import score
from streams import checked, pack

BIN = None


class StorageTests(unittest.TestCase):
    def test_checked_streams(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            file, archive = folder / 'a', folder / 'a.zst'
            contents = b'abcdefg' * 501
            file.write_bytes(contents)
            sha = digest(file)
            packed = pack(file, archive, sha)
            with checked(file, folder / 'from-raw', sha) as link:
                self.assertEqual(link.read_bytes(), contents)
            file.unlink()
            with checked(file, folder / 'from-pack', sha, packed) as link:
                self.assertEqual(link.read_bytes(), contents)
            with self.assertRaisesRegex(ValueError, 'changed packed'):
                with checked(file, folder / 'bad', sha, 'wrong'):
                    self.fail('changed packed bytes accepted')
            with self.assertRaisesRegex(ValueError, 'changed stream'):
                with checked(file, folder / 'wrong-raw', 'wrong', packed):
                    self.fail('changed raw digest accepted')
            with self.assertRaisesRegex(ValueError, 'round-trip failed'):
                pack(archive, folder / 'unrelated', 'wrong')


class SignalTests(unittest.TestCase):
    def setUp(self):
        if BIN is None:
            self.skipTest('pass a --phase bin directory')
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name)
        self.truth = np.full((24, 16, 64, 4), 128, 'u1')
        self.motion = np.zeros((24, 16, 64, 2), '<f2')
        self.kind = np.ones((24, 16, 64), 'u1')
        self.ids = np.ones_like(self.kind, '<u4')
        self.hud = np.zeros_like(self.kind)

    def check(self, delta):
        self.truth.tofile(self.path / 'truth.rgba')
        self.kind.tofile(self.path / 'id.bin')
        self.ids.tofile(self.path / 'instance.u32')
        self.hud.tofile(self.path / 'coverage.r8')
        self.motion.tofile(self.path / 'flow.bin')
        image = self.path / 'measured'
        observed = self.truth.copy()
        observed[12:] = self.truth[12:] + np.asarray(delta, dtype='i2').reshape(12, 1, -1, 1)
        observed.tofile(image)
        return measure(BIN / 'phase', self.path, image, 64, 16)

    def test_frequency_and_cross_cycle_units(self):
        record = self.check([0, 16, 0, -16] * 3)['all']
        ac, quarter, half, rest, _, lag4, combined, fraction, power, repeated = scores(record)
        self.assertEqual(record['tracks'], 1024)
        for value in (ac, quarter, combined):
            self.assertAlmostEqual(value, math.sqrt(128), places=4)
        for value in (half, rest, lag4):
            self.assertAlmostEqual(value, 0., places=4)
        self.assertAlmostEqual(power, 128, places=3)
        self.assertAlmostEqual(fraction, 1)
        self.assertEqual(repeated, 1e6)
        record = self.check([-16, 16] * 6)['all']
        self.assertAlmostEqual(scores(record)[2], 16., places=4)
        self.assertAlmostEqual(scores(record)[1], 0., places=4)
        self.assertAlmostEqual(scores(record)[4], 32., places=4)
        record = self.check([12] * 4 + [0] * 4 + [-12] * 4)['all']
        self.assertAlmostEqual(scores(record)[6], 0., places=4)
        self.assertAlmostEqual(scores(record)[8], 0., places=4)
        self.assertEqual(record['recurring'], 0)

    def test_inline_matched_controls(self):
        # A real score pass sets the single contrast gain. The second pass
        # verifies its all-pixel error before measuring complete tracks.
        args = SimpleNamespace(input=(64, 64), display=(64, 64), frames=24, warm=12, fps=30,
                               hud='hidden', camera='rest', resize=None, output=self.path, bin=BIN,
                               phase_bin=BIN, phase_matched=True, retain=[], pack=['zero-center'])
        image = np.full((24, 64, 64, 4), 64, 'u1')
        image[:, :, 32:, :3] = 192
        image[..., 3] = 255
        image.tofile(self.path / 'truth.rgba')
        rgb = image[..., :3].astype('f4') / 255.
        (((rgb + .055) / 1.055) ** 2.4).astype('<f2').tofile(self.path / 'truth.rgb16f')
        ones = np.ones(image.shape[:-1], 'u1')
        ones.tofile(self.path / 'id.bin')
        ones.astype('<u4').tofile(self.path / 'instance.u32')
        np.zeros((*ones.shape, 2), '<f2').tofile(self.path / 'flow.bin')
        np.zeros_like(ones).tofile(self.path / 'coverage.r8')
        image[:, :, 32:, :3] = 164
        image[::4, :, 30:33, :3] += 17
        source = self.path / 'image'
        image.tofile(source)
        result = score(args, self.path, source, 'zero-center', [])
        raw, matched = [row for row in result['cycles'] if row[1] == 'all']
        self.assertEqual(raw[2], 64*64)
        self.assertEqual(raw[-2:], ['raw', 1.])
        self.assertEqual(matched[-2], 'matched')
        self.assertGreater(matched[-1], 1.)
        self.assertEqual(matched[-1], result['settled']['match_gain'])
        self.assertEqual(result['packed_sha256'], digest(self.path / 'zero-center.rgba.zst'))

    def test_tracks_motion_and_visibility(self):
        self.motion[..., 0] = -1
        error = np.arange(64)[None, :] - np.arange(12)[:, None]
        rows = self.check(error)
        self.assertEqual(rows['all']['tracks'], (64-11)*16)
        self.assertAlmostEqual(scores(rows['all'])[0], 0., places=4)
        self.assertEqual(rows['mixed_footprint']['tracks'], 0)
        self.ids[14, :, 0:32] = 7
        rows = self.check(error)
        self.assertEqual(rows['all']['tracks'], (64-32-9)*16)
        self.motion[..., 0] = -.125
        self.ids.fill(1)
        self.ids[:, :, 0:32] = 7
        self.hud[:, :, 60:] = 128
        rows = self.check(error)
        self.assertGreater(rows['touched_hud']['tracks'], 0)
        self.assertGreater(rows['mixed_footprint']['tracks'], 0)
        self.assertGreater(rows['same_footprint']['tracks'], 0)


if __name__ == '__main__':
    if len(sys.argv) > 1:
        BIN = Path(sys.argv.pop(1)).resolve()
        load_build(BIN)
    unittest.main()
