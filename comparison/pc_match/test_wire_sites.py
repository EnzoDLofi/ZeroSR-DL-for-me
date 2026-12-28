"""Independent sparse reference checks for wire interiors, signed edges and merged counts."""
import csv
import json
import math
import tempfile
import unittest
from pathlib import Path

import numpy as np
from build import HERE, digest
from test_motion_bins import fixture
from wire_groups import COUNTS, region
from wire_sites import bins, check, records


class Sparse(unittest.TestCase):
    def test_region_ids(self):
        self.assertEqual(region('station', 13), 'rail')
        for i in range(508, 517):
            self.assertEqual(region('turbine', i), 'vertical-strips')
        for i in (0, 507, 557):
            with self.assertRaisesRegex(ValueError, 'fixture'):
                region('turbine', i)
        for i, name in ((466, 'other'), (467, 'grating'), (517, 'guard'), (553, 'diagonals')):
            self.assertEqual(region('turbine', i), name)

    def test_region_counts(self):
        for folder in ('scales', 'fullhd'):
            root = HERE / 'evidence' / folder / 'bins'
            wire = json.loads((root / 'wire.json').read_text())
            self.assertEqual(wire['bins_sha256'], digest(root / 'receipt.json'))
            self.assertEqual(wire['edges_sha256'], digest(root / 'edges.csv'))
            with (root / 'edges.csv').open() as file:
                edges = list(csv.DictReader(file))
            with (root / 'regions.csv').open() as file:
                regions = list(csv.DictReader(file))
            def match(row, reference):
                return all(row[k] == reference[k] for k in ('input', 'arm', 'geometry'))
            for total in edges:
                if total['target'] != 'all':
                    continue
                signed = [r for r in edges if match(r, total) and r['target'] != 'all']
                partition = [r for r in regions if match(r, total)]
                for subset in (signed, partition):
                    for k in COUNTS:
                        self.assertEqual(sum(int(r[k]) for r in subset), int(total[k]))
                    self.assertTrue(math.isclose(sum(float(r['temporal2']) for r in subset),
                                                 float(total['temporal2']), rel_tol=1e-6))

    def test_pulse(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)
            fixture(p)
            truth = np.fromfile(p / 'truth.rgba', 'u1').reshape(24, -1, 4)
            pulse = np.fromfile(p / 'pulse.rgba', 'u1').reshape(24, -1, 4)
            flow = np.fromfile(p / 'flow.bin', '<f2').reshape(24, -1, 2)
            ids = np.fromfile(p / 'instance.u32', '<u4').reshape(24, -1)
            kind = np.fromfile(p / 'id.bin', 'u1').reshape(24, -1)
            totals = bins(truth, flow, ids, kind, {'test': pulse}, 64, 64)
        known = {'arm': 'test', 'group': 'class', 'bin': 'wire', 'pixels': 64*12, 'tracked': 62*12,
                 'p64': 64*6, 'd16': 0, 'd32': 0, 'd64': 62*12, 'psnr': 10*math.log10(255**2/5000),
                 'flicker': 100., 'bias': 50., 'detail': 1.}
        check(totals, [known])
        self.assertEqual(next(iter(records('size', totals, collapse=False)))[2:5], ['3', 'boundary', 'all'])
        known['d64'] += 1
        with self.assertRaisesRegex(ValueError, 'populations'):
            check(totals, [known])

    def test_contrast(self):
        truth = np.full((24, 64, 4), 100, 'u1')
        truth[:, 18, :3] = 20
        truth[:, 21, :3] = 180
        ids = np.ones((24, 64), '<u4')
        ids[:, 32:] = 2
        kind = np.full((24, 64), 3, 'u1')
        flow = np.zeros((24, 64, 2), '<f2')
        result = bins(truth, flow, ids, kind, {'same': truth}, 8, 8)
        rows = list(records('size', result, collapse=True))
        support = {(r[3], r[4]): r[5] for r in rows}
        self.assertEqual(support['interior', 'all'], 48*12)
        self.assertEqual(support['boundary', 'all'], 16*12)
        self.assertEqual(support['interior', 'bright'], support['interior', 'dark'])
        self.assertGreater(support['interior', 'bright'], 0)
        self.assertTrue(all(not r[-1] for r in rows))


if __name__ == '__main__':
    unittest.main()
