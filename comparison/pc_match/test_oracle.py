"""Visibility and coverage checks. Pass a directory built with --oracle for renderer tests."""
import csv
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from build import digest
from clips import Clip, load_build
from oracle import ERRORS, METHODS, STAGES, read_bins, run_case, tables
from run import check_reference
from station_cache import prepare_case

BIN = None


class CoverageTests(unittest.TestCase):
    def test_no_imputed_success(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / 'bins.csv'
            row = {'frame': 0, 'state': 'reset', 'coverage': 'hole', 'kind': 1, 'reactive': 0, 'pixels': 7}
            for age in range(4):
                for stage in STAGES:
                    row[f'{stage}{age}'] = 7 if age == 0 and stage in ('in_view', 'visible') else 0
            for method in METHODS:
                for k in ERRORS:
                    row[method + '_' + k] = 0
            row.update(bilinear_n=7, bilinear_absolute=21, bilinear_squared=21)
            clip = Clip(64, 64, 128, 128, 1, 30, 'off')

            def collect():
                with path.open('w') as file:
                    writer = csv.DictWriter(file, list(row))
                    writer.writeheader()
                    writer.writerow(row)
                return read_bins(path, clip, 0)

            totals = collect()
            self.assertEqual(totals['settled', 'all']['filled_n'], 7)
            self.assertEqual(totals['settled', 'all']['checked_n'], 0)
            scores = []
            tables(totals, [], [], [], scores)
            arms = {r[2]: r[5:] for r in scores if r[:2] == ['settled', 'all']}
            self.assertIsNone(arms['checked'][0])
            self.assertEqual(arms['filled'][0], 1.)
            row['accepted1'] = 1
            with self.assertRaisesRegex(ValueError, 'per-donor visibility'):
                collect()
            row['accepted1'] = 0
            row['checked_n'] = 1
            with self.assertRaisesRegex(ValueError, 'supported-pixel count'):
                collect()


class GeometryTests(unittest.TestCase):
    def setUp(self):
        if BIN is None:
            self.skipTest('pass an --oracle bin directory')
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)

    def render(self, camera, pattern, resets=(0,)):
        clip = Clip(160, 90, 320, 180, 8, 30, pattern, resets)
        clip.write(self.folder)
        subprocess.run([BIN / 'station', self.folder, camera, '9', 'hidden', '0', '1', '4', 'base', '0'],
                       check=True)
        return clip

    def oracle(self, camera, clip):
        path = self.folder / 'report.csv'
        with path.open('w') as file:
            subprocess.run([BIN / 'oracle', self.folder, camera, '9', 'base'], stdout=file, check=True)
        return read_bins(path, clip, 4)

    def test_static_coverage_and_no_reference_leakage(self):
        clip = self.render('rest', 'rgss')
        data = self.oracle('rest', clip)
        all_pixels = data['settled', 'all']
        n = 320 * 180 * 4
        self.assertEqual(all_pixels['pixels'], n)
        # At exactly 2x, four rotated labels address four distinct output cells.
        self.assertEqual([all_pixels[f'footprint{i}'] for i in range(4)], [n//4] * 4)
        self.assertEqual(all_pixels['both'], 0)
        self.assertGreater(all_pixels['hole'], 0)
        self.assertGreater(all_pixels['prior_only'], n//2)
        self.assertEqual(all_pixels['unchecked_on_checked_n'], all_pixels['checked_n'])
        self.assertEqual(all_pixels['filled_n'], n)
        self.assertEqual(data['settled', 'entry']['pixels'], 0)
        # Reference colors change scores only. Every support count must survive.
        (self.folder / 'truth.rgba').write_bytes(b'\xff' * (8 * 320 * 180 * 4))
        altered = self.oracle('rest', clip)
        for key, counts in data.items():
            for name, count in counts.items():
                if not name.endswith(('_absolute', '_squared', '_severe')):
                    self.assertEqual(altered[key][name], count)
        self.assertNotEqual(all_pixels['checked_absolute'], altered['settled', 'all']['checked_absolute'])

    def test_rejects_even_one_changed_display_id(self):
        self.render('rest', 'rgss')
        path = self.folder / 'instance.u32'
        data = bytearray(path.read_bytes())
        data[0] ^= 1
        path.write_bytes(data)
        result = subprocess.run([BIN / 'oracle', self.folder, 'rest', '9', 'base'],
                                stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('geometry_disagreement=1 ', result.stderr)
        self.assertIn('different center geometry', result.stderr)

    def test_cached_geometry(self):
        clip = self.render('rest', 'rgss')
        record = {'settings': dict(camera='rest', scene='station', input=[160, 90], display=[320, 180],
                                   seed=9, bias='0', frames=8, warm=4, fps=30, spp=4, resize=None,
                                   hud='hidden', effect='base'),
                  'complete': True, 'sources': {'rgss': [{'files': clip.inspect(self.folder)}]},
                  'reference': check_reference(self.folder, clip.ow * clip.oh * clip.frames)}
        report = self.folder / 'report.json'
        report.write_text(json.dumps(record))
        record['report_sha256'] = digest(report)
        cache = self.folder / 'cache'
        cache.mkdir()
        prepare_case(BIN, self.folder, cache / 'sample')
        direct = self.oracle('rest', clip)
        reused, _ = run_case(BIN, self.folder, 'sample', record, 'rgss', cache)
        self.assertEqual(direct, reused)

    def test_cut_and_older_donors(self):
        clip = self.render('cut', 'rgss', (0, 4))
        data = self.oracle('cut', clip)
        reset = data['settled', 'reset']
        self.assertEqual(reset['pixels'], 320 * 180)
        self.assertEqual(reset['prior_n'], 0)
        self.assertEqual(reset['eligible1'], 0)
        self.assertEqual(data['whole', 'all']['eligible3'], 2 * 320 * 180)
        uncovered = data['settled', 'uncovered']
        self.assertGreater(uncovered['pixels'], 100)
        self.assertEqual(uncovered['accepted1'], 0)
        self.assertGreater(uncovered['accepted2'] + uncovered['accepted3'], 0)
        self.assertGreater(data['settled', 'entry']['pixels'], 0)


if __name__ == '__main__':
    if len(sys.argv) > 1:
        BIN = Path(sys.argv.pop(1)).resolve()
        load_build(BIN)
    unittest.main()
