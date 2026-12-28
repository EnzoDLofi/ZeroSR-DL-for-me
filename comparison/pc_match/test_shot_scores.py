"""Check compact per-shot summaries with public measurements and synthetic CPU traces."""
import csv
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent / 'longshot'))
import shot_scores as shots
from split import FRAMES, stats


class ShotTests(unittest.TestCase):
    def test_public_pilot(self):
        root = Path(__file__).resolve().parent / 'evidence/shot_scores'
        path = root / 'index.json'
        self.assertEqual(shots.digest(path), 'd52c8e4be1163664674c2644f565d1b1c39f2ce4b67acfdef75dc4be26ad78bf')
        proof = json.loads(path.read_text())
        for name, sha in proof['files'].items():
            self.assertEqual(shots.digest(root / name), sha)
        original = json.loads((root.parent / 'qualification/index.json').read_text())
        self.assertEqual(proof['workers']['trial'], original['workers']['trial'])
        self.assertEqual(proof['receipts']['public'], original['public_receipt'])
        terms = ('alpha', 'gradient', 'change', 'over16_ppm', 'over32_ppm',
                 'phase4_rms', 'alternating_rms', 'range16')
        reference = {(r['arm'], r['filter']): r for r in csv.DictReader(
            (root.parent / 'qualification/rows.csv').read_text().splitlines()) if r['scene'] == 'pilot'}
        checks = 0
        for r in csv.DictReader((root / 'scores.csv').read_text().splitlines()):
            if r['target'] == 'minimum' and r['fit'] == 'split':
                continue
            k = 'minimum' if r['target'] == 'minimum' else r['fit']
            self.assertEqual(r['available'], '1')
            self.assertEqual([r[f] for f in terms], [reference[r['arm'], k][f] for f in terms])
            checks += 1
        self.assertEqual(checks, 28)

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.trace = self.root / 'split.txt'
        self.data = {'targets': {'exact': 1, 'split': 1}, 'arms': {}}
        lines = []
        for i, name in enumerate(['zero', 'trial', *(k for k in shots.BASE if k != 'zero')]):
            arm = self.data['arms'][name] = {}
            for fit in ('raw', 'split', 'exact'):
                if (name, fit) in (('trial', 'split'), ('zero', 'exact')):
                    arm[fit] = {'matched': False}
                    continue
                values = {}
                for t in FRAMES:
                    n = 100 if t < 20 else 50
                    change = 50 + i * (1 if t < 20 else -1)
                    values[t] = (n, change, n, i, 1, 1, 1, 1, 1)
                    lines.append(f'pair {i} {fit} {t} ' + ' '.join(map(str, values[t])) + '\n')
                total = stats([values[t] for t in range(16, 24)])
                arm[fit] = {'late': total, 'trajectory': {'tracks': 1, 'four_rms': 1,
                            'alternating_rms': 1, 'phase_range16': 0}}
        self.trace.write_text(''.join(lines))
        self.data['trace_sha256'] = shots.digest(self.trace)

    def test_cycle_weight_and_missing_fits(self):
        rows, pairs, groups = shots.reduce_shot('synthetic', self.root, self.data, False, ['trial'])
        self.assertFalse(groups)
        self.assertTrue(all(len(r) == len(shots.SCORES) for r in rows))
        missing, = (r for r in rows if r[1] == 'trial' and r[3] == 'split')
        self.assertEqual(missing[4:6], [0, 1])
        self.assertTrue(all(x is None for x in missing[6:]))
        self.assertFalse(any(r[4] == 'split' for r in pairs))
        self.assertFalse(any(r[4] == 'exact' and r[2] == 'zero' for r in pairs))
        by_window = {r[5]: r for r in pairs if r[2] == 'zero'}
        self.assertEqual(by_window['16-23'][6], 600)
        self.assertEqual(by_window['16-23'][8], 0)
        self.assertAlmostEqual(by_window['16-19'][8], .01)
        self.assertAlmostEqual(by_window['20-23'][8], -.02)
        self.assertAlmostEqual(by_window['16-23'][9], 8e6/600)
        self.assertIsNone(shots.severe(self.data['arms'], 'trial', 'exact'))
        lower, _, _ = shots.reduce_shot('synthetic', self.root, self.data, True, ['trial'])
        self.assertEqual({r[3] for r in lower}, {'exact', 'split'})

    def test_reject_changed_trace(self):
        self.trace.write_text(self.trace.read_text() + self.trace.read_text().splitlines()[0] + '\n')
        with self.assertRaisesRegex(ValueError, 'changed'):
            shots.windows(self.root, self.data)
        self.data['trace_sha256'] = shots.digest(self.trace)
        with self.assertRaisesRegex(ValueError, 'duplicate'):
            shots.windows(self.root, self.data)

    def test_requires_entire_sealed_set(self):
        h = shots.holdout
        delivery = self.root / 'delivery.json'
        a = SimpleNamespace(stage='sealed', archive=self.root, results=self.root, delivery=delivery,
                            delivered=h.write(delivery, {}))
        a.verification = h.write(self.root / 'verified.json', {'split_sha256': {h.TESTS[0]: 'a'*64}})
        with patch.object(h, 'owner'), patch.object(shots, 'local'), \
             patch.object(shots.delivery, 'packet', return_value=({}, {})), \
             patch.object(shots.delivery, 'report', return_value={}):
            with self.assertRaisesRegex(ValueError, 'both shots'):
                shots.inputs(a)
            delivery.write_text('{}')
            with self.assertRaisesRegex(ValueError, 'invalid delivery'):
                shots.inputs(a)
