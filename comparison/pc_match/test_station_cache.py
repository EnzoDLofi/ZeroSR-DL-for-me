"""Compressed station controls must preserve exact scorer inputs and exclude side channels."""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from build import digest
from run import INPUT, TRUTH
from station_cache import unpack


@unittest.skipUnless(shutil.which('zstd'), 'zstd required')
class CacheTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.files = {**INPUT, 'source.txt': 1, 'ledger.txt': 1}
        self.data = {'reference': {}, 'sources': {'rgss': [{'files': {}}]}}
        for i, name in enumerate({**TRUTH, **self.files}):
            raw = self.root / name
            raw.write_bytes(bytes([i]) * 512)
            target = self.data['reference'] if name in TRUTH else self.data['sources']['rgss'][0]['files']
            target[name] = digest(raw)
            subprocess.run(['zstd', '-q', '--single-thread', raw], check=True)

    def test_scoring_without_engine_signals(self):
        with unpack(self.root, self.root, self.data) as (src, ref):
            self.assertEqual({p.name for p in src.iterdir()}, {'in.rgba', 'ledger.txt'})
            self.assertEqual({p.name for p in ref.iterdir()}, set(TRUTH) - {'coverage.r8'})
            for path in ref.iterdir():
                self.assertTrue(path.is_symlink())
                self.assertEqual(digest(path), self.data['reference'][path.name])
                subprocess.run(['cmp', path, self.root / path.name], check=True)
        self.assertFalse((ref / 'truth.rgb16f').exists())

    def test_cycle_score_has_hud_coverage_off_the_zero_path(self):
        with unpack(self.root, self.root, self.data, coverage=True) as (src, ref):
            self.assertEqual({p.name for p in src.iterdir()}, {'in.rgba', 'ledger.txt'})
            self.assertEqual({p.name for p in ref.iterdir()}, set(TRUTH))
            self.assertEqual(digest(ref / 'coverage.r8'), self.data['reference']['coverage.r8'])

    def test_reject_changed_control(self):
        self.data['reference']['flow.bin'] = 'wrong'
        with self.assertRaisesRegex(ValueError, 'bad cached flow'):
            with unpack(self.root, self.root, self.data):
                self.fail('corrupt cache reached replay')


if __name__ == '__main__':
    unittest.main()
