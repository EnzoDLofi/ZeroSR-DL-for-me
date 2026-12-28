"""A compact replay must point at the same predecessor as a raw capture."""
import json
from pathlib import Path
import tempfile
import unittest

from build import HERE, digest
import previous


class PreviousTests(unittest.TestCase):
    def test_index(self):
        index = HERE / 'evidence' / 'world' / 'provenance.json'
        self.assertEqual(previous.options(index, 'town-pan'),
                         ['--previous', index, '--previous-case', 'town-pan'])
        record, sha = previous.read(index, 'town-pan')
        self.assertEqual(sha, record['report_sha256'])
        self.assertEqual(record['settings']['scene'], 'town')
        with self.assertRaisesRegex(ValueError, 'case missing'):
            previous.read(index, 'other')
        with self.assertRaisesRegex(ValueError, 'unfinished replay'):
            previous.read(index, None)

    def test_capture(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            _, path = previous.options(root, 'custom')
            path.parent.mkdir()
            path.write_text(json.dumps({'complete': True}))
            self.assertEqual(previous.read(path, None)[1], digest(path))
            path.write_text('{"captures":{"custom":{"report_sha256":"wrong"}}}')
            with self.assertRaisesRegex(ValueError, 'incomplete replay index'):
                previous.read(path, 'custom')


if __name__ == '__main__':
    unittest.main()
