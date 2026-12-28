"""Private evidence stays local and changes are detected by the compact anchor."""
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from build import HERE, digest, tree
from retained import scan, seal, verify

PRIVATE = None
EVIDENCE = HERE / 'evidence'


class RetentionTests(unittest.TestCase):
    def setUp(self):
        case = tempfile.TemporaryDirectory()
        self.addCleanup(case.cleanup)
        self.root = Path(case.name)
        self.folder = self.root / 'set'
        self.folder.mkdir()
        self.clip = self.folder / 'clip sample'
        self.clip.write_bytes(b'video')
        self.path = self.root / 'SHA256SUMS'
        self.index = self.root / 'index.json'
        (self.root / 'ledger').write_bytes(b'labels')
        self.args = self.root, self.path, self.index
        self.names = ['set', 'ledger']

    def test_public_summary_and_private_manifest(self):
        record = seal(*self.args, self.names)
        self.assertEqual(record, verify(*self.args))
        self.assertEqual(json.loads(self.index.read_text()), record)
        self.assertEqual((record['files'], record['bytes']), (2, 11))
        self.assertEqual(self.path.stat().st_mode & 0o077, 0)
        self.assertNotIn(self.clip.name, self.index.read_text())
        self.assertNotIn(str(self.root), self.path.read_text())
        if shutil.which('sha256sum'):
            subprocess.run(['sha256sum', '--quiet', '-c', self.path], cwd=self.root, check=True)
        with self.assertRaisesRegex(ValueError, 'overwrite'):
            seal(*self.args, self.names)
        self.clip.write_bytes(b'other')
        with self.assertRaisesRegex(ValueError, 'changed retained group set'):
            verify(*self.args)
        self.path.write_text('changed')
        with self.assertRaisesRegex(ValueError, 'manifest differs'):
            verify(*self.args)

    def test_misses_and_extras(self):
        seal(*self.args, self.names)
        extra = self.folder / 'unanticipated'
        extra.write_bytes(b'extra')
        with self.assertRaisesRegex(ValueError, 'changed retained group'):
            verify(*self.args)
        extra.unlink()
        self.clip.unlink()
        with self.assertRaisesRegex(ValueError, 'empty retained group'):
            verify(*self.args)

    def test_scope_and_overlap(self):
        for invalid in (['.'], ['../label'], ['/var'], ['set', 'set'], ['set', 'set/clip sample']):
            with self.assertRaises(ValueError):
                scan(self.root, invalid)
        with self.assertRaisesRegex(ValueError, 'inside selected'):
            seal(self.root, self.folder / 'bad', self.index, self.names)
        (self.root / 'alias').symlink_to(self.folder)
        with self.assertRaisesRegex(ValueError, 'symlink'):
            scan(self.root, ['alias/clip sample'])
        (self.folder / 'link').symlink_to(self.clip)
        with self.assertRaisesRegex(ValueError, 'symlink'):
            scan(self.root, self.names)


class CampaignTests(unittest.TestCase):
    def test_anchor(self):
        anchor = json.loads((EVIDENCE / 'retained.json').read_text())
        self.assertEqual(anchor['schema'], 1)
        for key in ('files', 'bytes'):
            self.assertEqual(anchor[key], sum(group[key] for group in anchor['groups'].values()))
        self.assertRegex(anchor['manifest_sha256'], r'^[0-9a-f]{64}$')

    def test_private_captures(self):
        if PRIVATE is None:
            self.skipTest('pass the private manifest root to check retained evidence')
        verify(PRIVATE, PRIVATE / 'RETAINED.sha256', EVIDENCE / 'retained.json')

        def check_sources(family, builds, report_dir):
            index = json.loads((EVIDENCE / family / 'provenance.json').read_text())
            original, = index['builds'].values()
            for tool, sha in original['bin_sha256'].items():
                self.assertEqual(digest(PRIVATE / builds / tool), sha)
            for name, capture in index['captures'].items():
                report = PRIVATE / report_dir(name) / name / 'report.json'
                self.assertEqual(digest(report), capture['report_sha256'])
            return index['captures']

        world = check_sources('world', 'b2', lambda name: 'controls' if name.startswith('pan-') else 'suite')
        textures = PRIVATE / 'world-textures'
        self.assertEqual({item['textures'] for item in world.values()},
                         {tree(textures / f'tex{i}', '*.rgba') for i in range(6)})
        step = json.loads((EVIDENCE / 'step-baseline.json').read_text())
        self.assertEqual(step['textures'], tree(textures / 'tau', '*.rgba'))

        def station_folder(name):
            if name == 'station-pan':
                return 'station-redraw'
            return 'station-primary' if name.startswith('station-') else 'station-controls'

        station = check_sources('station', 'station-v1', station_folder)
        cache = json.loads((PRIVATE / 'station-cache' / 'index.json').read_text())
        self.assertEqual(len(cache['cases']), 6)
        for name, sha in cache['cases'].items():
            self.assertEqual(sha, station[name]['report_sha256'])
            self.assertEqual(sha, digest(PRIVATE / 'station-cache' / name / 'report.json'))

        turbine = check_sources('turbine', 'station-v1', lambda _: 'turbine-base')
        for case, data in turbine.items():
            self.assertEqual(digest(PRIVATE / 'cycles-v2' / case / 'index.json'), data['engine']['index_sha256'])
        for kind in ('station', 'turbine'):
            comparison = EVIDENCE / 'controllers' / kind / 'comparison.json'
            self.assertEqual(digest(comparison), digest(PRIVATE / (kind + '-controller-windows') / 'comparison.json'))
            for label, model in json.loads(comparison.read_text())['controllers'].items():
                name = 'control-chain' if label == 'control' else label
                programs = 'preview-replay' if name == 'preview' else 'cycles-bin-' + name
                self.assertEqual(model['zero_sha256'], digest(PRIVATE / programs / 'zero'))
                folder = ('all-' if kind == 'station' else 'turbine-') + name
                for case, result in model['captures'].items():
                    self.assertEqual(result['report_sha256'], digest(PRIVATE / folder / case / 'report.json'))


if __name__ == '__main__':
    if len(sys.argv) > 1 and not sys.argv[1].startswith('-'):
        PRIVATE = Path(sys.argv.pop(1))
    unittest.main()
