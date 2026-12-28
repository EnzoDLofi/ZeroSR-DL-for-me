"""Offline controls for the two-driver replay. The device traces stay private."""

import copy
import json
import unittest

import android_post as audit

ROOT = audit.HERE / "evidence"


class AndroidPost(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.path = ROOT / "android-post.json"
        cls.report = json.loads(cls.path.read_bytes())

    def test_replay_and_worker_identity(self):
        audit.verify(self.report)
        builds = self.report["picture"]["build"]
        self.assertEqual(
            audit.digest(self.path), "e4e028dc8b554a1ac38695b4b5cfbf3d7b68627e9042827ae06e767c54c305b0"
        )
        self.assertEqual(
            builds["rw"]["public"], json.loads((ROOT / "rw2/index.json").read_bytes())["fixed"]
        )
        self.assertEqual(
            builds["ac"]["public"], "ef907125e3a2891966c402a81c574886cc47eeedaad6239b422111bbd4902424"
        )
        self.assertEqual(
            builds["ac"]["public"], json.loads((ROOT / "ac/index.json").read_bytes())["fixed"]
        )
        self.assertNotEqual(builds["rw"]["android"], builds["ac"]["android"])
        self.assertEqual(audit.digest(audit.Path(audit.__file__)), self.report["analysis"])
        self.assertEqual(audit.digest(audit.Path(audit.readback.__file__)), self.report["readback"])

    def test_group_and_phase_order(self):
        self.assertEqual([len(audit.expected(k)) for k in audit.SEQUENCES], [16, 32, 32])
        bad = copy.deepcopy(self.report)
        bad["paced"]["items"][1:3] = reversed(bad["paced"]["items"][1:3])
        with self.assertRaisesRegex(ValueError, "sequence"):
            audit.verify(bad)
        bad["paced"]["items"].pop()
        with self.assertRaisesRegex(ValueError, "wrong measurements"):
            audit.verify(bad)

    def test_measured_witnesses_are_distinct(self):
        for key, value, message in (
            ("fresh", False, "wrong cache"),
            ("enhanced", 0, "insufficient post work"),
            ("inputs", 191, "insufficient post work"),
            ("gpu", [5, 4, 3, 2], "timing order"),
            ("overs", 5, "deadline count"),
        ):
            with self.subTest(key):
                bad = copy.deepcopy(self.report)
                a = next(r for r in bad["paced"]["items"] if r["name"] == "turnip-720-0-rw-1-60")
                self.assertNotEqual(a[key], value)
                a[key] = value
                with self.assertRaisesRegex(ValueError, message):
                    audit.verify(bad)
        for key, value in (
            ("matched", 119),
            ("offset", 1),
            ("misses", [3]),
            ("fence_us", 0),
            ("interval_us", 15000),
            ("htp_us", 10),
        ):
            with self.subTest(key):
                bad = copy.deepcopy(self.report)
                bad["paced"]["items"][0]["rate"][key] = value
                with self.assertRaisesRegex(ValueError, "timing"):
                    audit.verify(bad)

    def test_picture_and_timing_cannot_be_exchanged(self):
        bad = copy.deepcopy(self.report)
        bad["more"]["build"]["ac"]["android"] = self.report["more"]["build"]["rw"]["android"]
        with self.assertRaisesRegex(ValueError, "build changed"):
            audit.verify(bad)
        bad = copy.deepcopy(self.report)
        bad["picture"]["items"][1]["image"] = "0" * 64
        with self.assertRaisesRegex(ValueError, "off or inactive"):
            audit.verify(bad)
        for key, value in (("pixels", 1), ("psnr", 37), ("severe_ppm", 0), ("rgb2", 0)):
            with self.subTest(key):
                bad = copy.deepcopy(self.report)
                s = next(
                    r["scores"]
                    for r in bad["picture"]["items"]
                    if "scores" in r and r["scores"]["severe"] > 0
                )
                s[key] = value
                with self.assertRaisesRegex(ValueError, "RGB score"):
                    audit.verify(bad)

    def test_cache_provenance_and_off_switch(self):
        def controls():
            records = []
            seen = set()
            for name, (driver, size, _, shader, post, fps) in audit.expected("more").items():
                token = driver, size, shader, post
                first = token not in seen
                cache = [512, "a" * 64]
                records.append(
                    {
                        "case": name,
                        "driver": driver,
                        "size": size,
                        "shader": shader,
                        "post": post,
                        "fps": fps,
                        "first": first,
                        "cache_before": None if first else cache,
                        "cache_after": cache,
                        "pre": {
                            "confirmed_now": True,
                            "npu_running": True,
                            "game": False,
                            "idle_ms": 301000,
                        },
                    }
                )
                seen.add(token)
            return records

        audit.rows("more", controls())
        for key, value in (("cache_before", [512, "b" * 64]), ("first", True), ("post", 1)):
            bad = controls()
            bad[-1][key] = value
            with self.subTest(key), self.assertRaises(ValueError):
                audit.rows("more", bad)
        bad = controls()
        bad[0]["pre"]["game"] = True
        with self.assertRaisesRegex(ValueError, "isolation"):
            audit.rows("more", bad)

    def test_p95_nearest_rank(self):
        self.assertEqual(audit.summary(list(range(120, 0, -1))), [1, 60.5, 114, 120])
