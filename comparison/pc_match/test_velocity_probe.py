"""Tests for replay rebuilds and the velocity ledger, without a device or private data."""

import copy
import json
import tempfile
import unittest
from pathlib import Path

import numpy as np

import rebuild_post as rebuild
import velocity_probe as probe
from build import HERE, SR


def manifest():
    return json.loads((HERE / "evidence/aa/index.json").read_bytes())["override"]


class PostReconstruction(unittest.TestCase):
    def test_baseline_or_sibling_and_fresh_target(self):
        index = json.loads((HERE / "evidence/ab/index.json").read_bytes())
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            with self.assertRaisesRegex(ValueError, "one replay layout"):
                rebuild.reconstruct(index, root, root / "trial", True, control=True)
            with self.assertRaisesRegex(ValueError, "fresh output"):
                rebuild.reconstruct(index, root, root)
            if hasattr(Path, "symlink_to"):
                target = root / "fresh"
                link = root / "alias"
                try:
                    link.symlink_to(target, target_is_directory=True)
                except OSError:
                    self.skipTest("symlink creation unavailable")
                with self.assertRaisesRegex(ValueError, "fresh output"):
                    rebuild.reconstruct(index, root, link)
                self.assertFalse(target.exists())

    def test_single_shader_receipt(self):
        m = manifest()
        old = copy.deepcopy(m)
        r = rebuild.normalize(m)
        self.assertEqual(m, old)
        self.assertEqual(r["flags"], {"jsr_post_half.frag": ["JSR_POST"]})
        self.assertEqual(r["ordinary_spirv"], {"jsr_acc_half.frag": old["ordinary_spirv"]})
        self.assertTrue(rebuild.shader_diff({"override": m}).startswith(b"--- a/compositor/"))

    def test_reject_missing_input_or_define(self):
        for k, v in (
            ("revision", "latest"),
            ("inputs", {}),
            ("flags", []),
            ("source", "a" * 63),
            ("ordinary_spirv", "x" * 64),
        ):
            with self.subTest(k=k), self.assertRaises(ValueError):
                rebuild.normalize({**manifest(), k: v})

    def test_refuse_incomplete_sets(self):
        r = rebuild.normalize(manifest())
        r["source"]["jsr_acc.frag"] = "a" * 64
        with self.assertRaisesRegex(ValueError, "post shader coverage"):
            rebuild.normalize(r)
        r["source"] = {"../path": "a" * 64}
        with self.assertRaisesRegex(ValueError, "sources"):
            rebuild.normalize(r)

    def test_patch_integrity_and_named_target(self):
        m = manifest()
        m["diff"][0] = "--- a/../other"
        with self.assertRaisesRegex(ValueError, "shader difference"):
            rebuild.shader_diff({"override": m})
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "compositor").mkdir()
            name = "jsr_acc_half.frag"
            src = root / "compositor" / name
            src.write_bytes(b"text\n")
            r = rebuild.normalize({**m, "source": rebuild.digest(src)})
            with self.assertRaisesRegex(ValueError, "patch target"):
                rebuild.patch_sources(root, r, b"--- a/../other\n+++ b/compositor/jsr_acc_half.frag\n")
            self.assertEqual(src.read_bytes(), b"text\n")


class VelocityReadback(unittest.TestCase):
    def test_measured_probe(self):
        data = json.loads((HERE / "evidence/velocity.json").read_bytes())
        ab = json.loads((HERE / "evidence/ab/index.json").read_bytes())
        fit = json.loads((probe.MOTION / "velocity-fit.json").read_bytes())
        self.assertEqual(data["fit"], fit["params"])
        self.assertEqual(data["grid"], fit["programs"]["grid"])
        self.assertEqual(data["build"]["patch"], ab["override"]["patch"])
        self.assertEqual(data["build"]["revision"], rebuild.LEDGER)
        self.assertEqual(data["analysis"], rebuild.digest(Path(probe.__file__)))
        self.assertEqual(set(data["scenes"]), set(probe.flow.SCENES))
        rows = [s["result"] for s in data["scenes"].values()]
        for r in rows:
            probe.verify(r)
        self.assertEqual(sum(r["sites"] for r in rows), 1766592)
        self.assertEqual(sum(r["different"] for r in rows), 4)
        self.assertEqual(sum(r["offset_different"] for r in rows), 1)

    def test_normalized_coordinates_at_motion_boundary(self):
        tile = np.zeros((45, 80, 4), "<f2")
        tile[25:27, 40:42, 0] = [[-0.008064, -0.06204], [-37.19, -37.22]]
        p = np.array([[658, 410]], "f")
        cut = np.float32(8 / 3)
        nominal = probe.vg.read_tile(tile.astype("f"), p)[0, 0] * cut
        actual = probe.sample(tile, p)[0, 0] * cut
        self.assertGreater(nominal, -12.5)
        self.assertLess(actual, -12.5)
        self.assertLess(abs(nominal - actual), 0.0002)

    def test_features_match_training_on_dyadic_input(self):
        rng = np.random.default_rng(431)
        tiles = rng.integers(-4, 5, (5, 1, 4, 4, 4)).astype("f") / 4
        tiles[..., 2:] = abs(tiles[..., 2:])
        frames = rng.integers(0, 256, (5, 64, 64), dtype="u1")
        p = np.array([[18, 22], [26, 38], [34, 46]], "f")
        labels = np.zeros((5, 4), "f")
        labels[3, 2:] = [0.5, -0.5]
        args = frames, tiles, labels, 4, p, np.full(2, 0.5, "f")
        x, vectors, offset, active = probe.vg.build(*args)
        result = probe.features_at(*args)
        for a, b in zip(result, (x[:, :16], vectors[:, :4], offset, active), strict=True):
            np.testing.assert_array_equal(a, b)

    def test_packing(self):
        n = np.arange(1024)
        u = n[(n % 32 != 16) & (n // 32 != 16)].astype("<f2")
        pair = probe.decode(u)
        self.assertEqual(pair.shape, (961, 2))
        self.assertEqual(pair.min(), -15)
        self.assertEqual(pair.max(), 15)
        self.assertTrue(np.array_equal(u, (pair[:, 0] & 31) + 32 * (pair[:, 1] & 31)))
        for k in (16, 512, -1, 1024, 2.5, np.nan, np.inf):
            with self.subTest(k=k), self.assertRaises(ValueError):
                probe.decode(np.array([k]))

    def test_bindings(self):
        src = (SR / "temporal_bench/chain_replay.c").read_text()
        code = probe.instrument(src)
        self.assertIn("motion && recorded.post && g_acc.c.post_ready ? 9 : 7", code)
        self.assertIn("at[7] + extra", code)
        self.assertIn("memset(believe + at[7], 0, extra)", code)
        for bad in (code, src + src):
            with self.assertRaisesRegex(ValueError, "replay location"):
                probe.instrument(bad)

    def test_planes(self):
        raw = np.zeros((24, 32 + 3 * 16 * 16 + (4 * 4 + 7) * 8), dtype="u1")
        raw[8, 31] = 1
        raw[10, -56] = 1
        plain, tiles, grid, phase = probe.unpack(raw, 16, 16)
        self.assertEqual(plain.shape, (24, 800))
        self.assertEqual(grid.shape, (24, 4, 4, 4))
        self.assertFalse(grid.any())
        self.assertTrue(tiles[8].any())
        self.assertTrue(phase[10].any())
        with self.assertRaisesRegex(ValueError, "size"):
            probe.unpack(raw[:, 1:], 16, 16)

    def test_no_masked_disagreement(self):
        r = {
            "sites": 50000,
            "active": 48067,
            "nonzero": 34000,
            "different": 1,
            "gather_tie": 0,
            "offset_different": 1,
            "offset_unexplained": 0,
            "far_from_tie": 0,
            "over_step": 0,
            "boundary_checks": 0,
            "unmatched": 0,
        }
        probe.verify(r)
        for k, v in (
            ("active", 0),
            ("nonzero", 0),
            ("different", 100),
            ("offset_different", 100),
            ("offset_unexplained", 1),
            ("far_from_tie", 1),
            ("over_step", 1),
            ("unmatched", 1),
        ):
            with self.subTest(k=k), self.assertRaises(ValueError):
                probe.verify({**r, k: v})


if __name__ == "__main__":
    unittest.main()
