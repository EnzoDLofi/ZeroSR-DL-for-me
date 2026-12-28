"""Small synthetic checks of adjacent-pair support, phase labels and the spatial error tails."""
import csv
import json
import subprocess
import sys
import tempfile
import unittest
from collections import defaultdict
from pathlib import Path

import numpy as np
from build import HERE, digest
from clips import Clip
from measure import measure
from motion_bins import (
    ARMS,
    DELTA,
    FIELDS,
    PEAK,
    check_cell,
    class_cycles,
    compare_scores,
    compile_worker,
    groups,
    measures,
    read_cells,
    reduce_cells,
)

TOOLS = None


def fixture(root):
    clip = Clip(64, 64, 64, 64, 24, 30., 'rgss')
    shape = (24, 64, 64)
    t = np.arange(24)[:, None, None]
    rgb = np.full((*shape, 4), 100, 'u1')
    rgb[..., 3] = 255
    rgb[:, :, 31, :3] = 80
    rgb.tofile(root / 'truth.rgba')
    (((rgb[..., :3].astype('f4')/255 + .055)/1.055)**2.4).astype('<f2').tofile(root / 'truth.rgb16f')
    classes = np.ones(shape, 'u1')
    classes[..., 31] = 3
    ids = classes.astype('<u4')
    ids[..., 50:] = 5
    ids[..., 4] = 10 + t[..., 0]
    ids.tofile(root / 'instance.u32')
    classes.tofile(root / 'id.bin')
    flow = np.zeros((*shape, 2), '<f2')
    flow[..., 0] = .25
    flow[:, 4, :, 0] = 32
    flow.tofile(root / 'flow.bin')
    a = rgb.copy()
    a[..., :3] += ((t % 2)*100).astype('u1')[..., None]
    a.tofile(root / 'pulse.rgba')
    return clip


class Histograms(unittest.TestCase):
    def test_partitions(self):
        names = dict(groups((3, 2, 6, 4, 1, 0)))
        self.assertEqual(names['wire-shape-previous'], '7-8/mixed')
        self.assertEqual(names['wire-shape-speed'], '7-8/ge32')
        self.assertEqual(names['phase'], '2')
        self.assertEqual(dict(groups((1, 1, 1, 2, 0, 1)))['wire-distance'], 'adjacent')

    def test_counts(self):
        cell = dict.fromkeys(FIELDS, 0)
        cell.update(n=4, p0=2, p64=2)
        check_cell((1, 2, 0, 2, 2, 1), cell)
        stats = measures(cell)
        self.assertIsNone(stats['flicker'])
        self.assertEqual(stats['severe_ppm'], 500000)
        with self.assertRaisesRegex(ValueError, 'key'):
            check_cell((3, 2, 0, 2, 2, 1), cell)
        with self.assertRaisesRegex(ValueError, 'histogram'):
            check_cell((1, 2, 0, 2, 0, 1), cell)

    def test_cycle_contract(self):
        names = ('sky', 'opaque', 'foliage', 'wire', 'actor', 'held', 'hud', 'live', 'all',
                 'same_footprint', 'mixed_footprint', 'touched_hud', 'no_hud')
        records = []
        result = {'cycles': records, 'settled': {'match_gain': .5}}
        images = {'trial': (None, 'zero-accum', result)}
        for label, gain in (('raw', 1.), ('matched', .5)):
            for group in names:
                n = int(group in ('wire', 'all', 'mixed_footprint', 'no_hud'))
                records.append(['zero-accum', group, n, 2, n/2, 5., 4., 3., 0., 6., 4., 5., 1., 0., 0.,
                                label, gain])
        rows = class_cycles('test', images)
        self.assertEqual(len(rows), 26)
        self.assertEqual(rows[0][1], 'trial')
        records[-1][-1] = .49
        with self.assertRaisesRegex(ValueError, 'contrast'):
            class_cycles('test', images)

    def test_archived_measurements(self):
        projections = ('phase', 'speed', 'class', 'shape', 'previous', 'wire-distance',
                       'wire-phase', 'wire-speed', 'wire-shape', 'wire-previous', 'wire-shape-previous',
                       'wire-shape-speed')
        for label in ('scales', 'fullhd'):
            root = HERE / 'evidence' / label
            folder = root / 'bins'
            proof = json.loads((folder / 'receipt.json').read_text())
            self.assertEqual(proof['proof_sha256'], digest(root / 'provenance.json'))
            for table, sha in proof['tables'].items():
                self.assertEqual(digest(folder / (table + '.csv')), sha)
            pairs = defaultdict(dict)
            with (folder / 'histograms.csv').open() as src:
                for row in csv.DictReader(src):
                    group = pairs[row['input'], row['arm']]
                    key = row['group'], row['bin']
                    self.assertNotIn(key, group)
                    group[key] = row
                    self.assertEqual(sum(int(row[k]) for k in PEAK), int(row['pixels']))
                    self.assertEqual(sum(int(row[k]) for k in DELTA), int(row['tracked']))
            self.assertEqual(set(pairs), {(size, name) for size in proof['sizes'] for name in ARMS})
            for (size, arm), values in pairs.items():
                self.assertEqual(int(values['all', 'all']['pixels']), 12*1920*1080)
                original = pairs[size, 'zero-accum']
                self.assertEqual(values.keys(), original.keys())
                for projection in projections:
                    target = values['class', 'wire'] if projection.startswith('wire-') and \
                        projection != 'wire-distance' else values['all', 'all']
                    rows = [v for (p, _), v in values.items() if p == projection]
                    for k in ('pixels', 'tracked', 'added', 'removed', 'worse', *PEAK, *DELTA):
                        self.assertEqual(sum(int(r[k]) for r in rows), int(target[k]))
                for k, record in values.items():
                    self.assertEqual(record['tracked'], original[k]['tracked'])
                    self.assertEqual(int(record['added']) - int(record['removed']),
                                     sum(int(record[x])-int(original[k][x]) for x in DELTA[3:]))

    def test_compiled_pair(self):
        if not TOOLS:
            self.skipTest('supply the directory containing metrics to run the compiled fixture')
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp)
            binary = compile_worker(path)
            clip = fixture(path)
            result = path / 'bins.csv'
            names = ('pulse', 'truth')
            images = [path / (n + '.rgba') for n in names]
            with result.open('x') as out:
                subprocess.run([binary, path, '64', '64', *images], stdout=out, check=True)
            table = read_cells(result, names)
            for name, image in zip(names, images, strict=True):
                expected = measure(TOOLS / 'metrics', path, image, clip, 12, path / (name + '.jsonl'))
                compare_scores(reduce_cells(table[name]), expected)
            pulse = reduce_cells(table['pulse'])
            wire = pulse['class', 'wire']
            self.assertEqual(wire['n'], 12*64)
            self.assertEqual(wire['p64'], 6*64)
            self.assertEqual(wire['d64'], wire['tracked'])
            self.assertEqual(pulse['wire-shape', '4-6']['n'], wire['n'])
            self.assertEqual(pulse['wire-distance', 'adjacent']['n'], 2*wire['n'])
            self.assertEqual(pulse['speed', 'ge32']['n'], 12*64)
            self.assertEqual(pulse['phase', '3']['p64'], 3*64*64)
            self.assertEqual(pulse['phase', '2']['p64'], 0)
            self.assertGreater(pulse['previous', 'changed']['n'], 0)
            self.assertGreater(pulse['wire-previous', 'mixed']['tracked'], 0)
            self.assertGreater(pulse['shape', 'seam']['n'], 0)
            still = reduce_cells(table['truth'])['all', 'all']
            self.assertEqual(still['removed'], still['tracked'])
            self.assertEqual(still['added'], 0)
            self.assertEqual(still['temporal2'], 0.)
            with result.open('a') as out:
                out.write(result.read_text().splitlines()[1] + '\n')
            with self.assertRaisesRegex(ValueError, 'duplicate'):
                read_cells(result, names)
            images[0].write_bytes(b'')
            bad = subprocess.run([binary, path, '64', '64', *images], capture_output=True, check=False)
            self.assertNotEqual(bad.returncode, 0)


if __name__ == '__main__':
    if len(sys.argv) == 2:
        TOOLS = Path(sys.argv.pop())
    unittest.main()
