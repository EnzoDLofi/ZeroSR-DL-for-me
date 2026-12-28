"""Cross-check the compact station tables without a GPU, a game or an SDK."""
from collections import defaultdict
import csv
import json
import unittest

from build import HERE, digest
from oracle import COVER
from station import PRIMARY

EVIDENCE = HERE / 'evidence'
FOLDER = EVIDENCE / 'visibility'


def rows(name):
    with (FOLDER / (name + '.csv')).open() as data:
        for row in csv.DictReader(data):
            yield tuple(row.pop(k) for k in ('case', 'pattern', 'window', 'group')), row


class VisibilityTests(unittest.TestCase):
    def test_identity(self):
        source = EVIDENCE / 'station' / 'provenance.json'
        captures = json.loads(source.read_text())['captures']
        audit = json.loads((FOLDER / 'audit.json').read_text())
        self.assertEqual(digest(source), audit['provenance_sha256'])
        self.assertEqual(len(audit['captures']), len(PRIMARY) * 2)
        for name in PRIMARY:
            for pattern in ('rgss', 'off'):
                record = audit['captures'][name + '-' + pattern]
                self.assertEqual(record['report_sha256'], captures[name]['report_sha256'])
                self.assertEqual(record['geometry_disagreement'], 0)
                self.assertEqual(record['excluded_edge'], 0)
                self.assertEqual(record['scored'] + record['excluded_hud'], 1920 * 1080 * 24)

    def test_denominators(self):
        counts = {key: {k: int(x) for k, x in row.items()} for key, row in rows('coverage')}
        methods, ages = defaultdict(set), defaultdict(set)
        for key, row in counts.items():
            self.assertEqual(row['pixels'], sum(row[k] for k in COVER))
            if key[-1] == 'all':
                self.assertEqual(row['pixels'], sum(counts.get((*key[:-1], group), {}).get('pixels', 0)
                                                    for group in ('visible', 'entry', 'uncovered', 'reset')))
        for key, row in rows('errors'):
            method = row['method']
            methods[key].add(method)
            n = int(row['supported'])
            co = counts[key]
            expected = {
                'bilinear': co['pixels'], 'filled': co['pixels'],
                'current': co['current_only'] + co['both'],
                'prior': co['prior_only'] + co['both'],
                'checked': co['pixels'] - co['hole'],
                'unchecked_on_checked': co['pixels'] - co['hole'],
            }
            if method in expected:
                self.assertEqual(n, expected[method])
            self.assertAlmostEqual(float(row['fraction']), n / co['pixels'], places=6)
            if not n:
                self.assertFalse(row['mae'] or row['severe_ppm'] or row['psnr'])
        for key, row in rows('donors'):
            age = int(row['age'])
            ages[key].add(age)
            n = int(row['accepted'])
            self.assertLessEqual(n, int(row['visible']))
            self.assertLessEqual(n, int(row['reciprocal']))
            if key[-1] == 'uncovered' and age == 1:
                self.assertEqual(n, 0)
        for key in counts:
            self.assertEqual(ages[key], {0, 1, 2, 3})
            self.assertEqual(len(methods[key]), 8)


if __name__ == '__main__':
    unittest.main()
