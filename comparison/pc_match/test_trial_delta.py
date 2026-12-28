import csv
from decimal import Decimal
import json
import shutil
import tempfile
import unittest
from pathlib import Path

from trial_delta import compare, digest, load


ROOT = Path(__file__).parent / 'evidence'


class TrialDeltaTests(unittest.TestCase):
    def test_frozen_controls(self):
        pairs = compare(ROOT / 'rw2', ROOT / 'gn')
        meta = json.loads((ROOT / 'gn' / 'index.json').read_text())
        self.assertEqual(digest(ROOT / 'gn' / 'post_weights.glsl.txt'),
                         meta['override']['inputs']['post_weights.glsl'])
        self.assertEqual(len(pairs), 23)
        self.assertTrue(all(not any(pairs[key]) for key in ('station-still', 'turbine-still')))
        self.assertEqual(sum(r[0] > 0 for r in pairs.values()), 18)
        self.assertEqual(sum(r[4] > 0 for r in pairs.values()), 21)

    def test_no_swapping_the_peer(self):
        with self.assertRaisesRegex(ValueError, 'peer'):
            compare(ROOT / 'gn', ROOT / 'rw2')

    def test_round_the_report_once(self):
        # Independent seven-digit columns can lose a digit when subtracted again.
        _, _, a = load(ROOT / 'rw2')
        _, _, b = load(ROOT / 'aa')
        key = ('turbine-pan', 'precision-zero-accum')
        self.assertEqual(b[key][3] - a[key][3], Decimal('-0.4889301'))
        self.assertEqual(compare(ROOT / 'rw2', ROOT / 'aa')['turbine-pan'][3], Decimal('-0.488930'))

    def test_no_allowance_for_one_different_digit(self):
        with tempfile.TemporaryDirectory() as work:
            folder = Path(work) / 'trial'
            shutil.copytree(ROOT / 'aa', folder)
            table = folder / 'scores.json'
            scores = json.loads(table.read_text())
            column = scores['public']['scores']['turbine-pan']
            column[3] = str(Decimal(column[3]) + Decimal('0.000001'))
            table.write_text(json.dumps(scores))
            with self.assertRaisesRegex(ValueError, 'changed trial measurements'):
                compare(ROOT / 'rw2', folder)
            manifest = folder / 'index.json'
            index = json.loads(manifest.read_text())
            index['assets'][table.name] = digest(table)
            manifest.write_text(json.dumps(index))
            with self.assertRaisesRegex(ValueError, 'different reference deltas'):
                compare(ROOT / 'rw2', folder)

    def test_one_changed_reference(self):
        with tempfile.TemporaryDirectory() as work:
            folder = Path(work) / 'trial'
            shutil.copytree(ROOT / 'gn', folder)
            table = folder / 'deltas.csv'
            with table.open() as f:
                rows = list(csv.DictReader(f))
            cell = next(r for r in rows if (r['condition'], r['reference']) == ('turbine-pan', 'fsr4-rgss'))
            cell['flicker'] = '0.01234'
            with table.open('w', newline='') as f:
                writer = csv.DictWriter(f, fieldnames=rows[0])
                writer.writeheader()
                writer.writerows(rows)
            with self.assertRaisesRegex(ValueError, 'changed public evidence'):
                load(folder)
            manifest = folder / 'index.json'
            index = json.loads(manifest.read_text())
            index['assets'][table.name] = digest(table)
            manifest.write_text(json.dumps(index))
            with self.assertRaisesRegex(ValueError, 'different reference deltas'):
                compare(ROOT / 'rw2', folder)


if __name__ == '__main__':
    unittest.main()
