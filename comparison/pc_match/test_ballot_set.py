"""The decoder sees no identities until every synthetic pair passes."""
from copy import deepcopy
import json
from pathlib import Path
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent / 'longshot'))
from ballot_set import decode, neutral
from instrument import digest
from review import build_tracks


@unittest.skipUnless(shutil.which('ffmpeg'), 'FFmpeg required')
class ReviewSet(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        view, private = self.root / 'view', self.root / 'private'
        view.mkdir()
        private.mkdir()
        index = view / 'index.html'
        index.write_text('Synthetic review')
        proof = {'index': digest(index), 'sets': {}, 'commitment': 'frozen', 'verification': 'verified'}
        tracks = []
        for i, arm in enumerate(('zero', 'dlss', 'fsr4', 'sample')):
            source = self.root / (arm + '.rgba')
            source.write_bytes(b''.join(bytes((30*i, f, 127, 255))*256 for f in range(3)))
            tracks.append((arm, source, 'fixture', {'sha256': digest(source)}))
        self.files = []
        for i in (1, 2):
            code = 'set-0' + str(i)
            key = private / (code + '-key.json')
            build_tracks(view / code, i, {'display': [16, 16], 'frames': 3, 'fps': 60}, tracks, key=key)
            page = view / code / 'index.html'
            spec = neutral(page)
            proof['sets'][code] = {'label': 'fixture' + str(i), 'candidate': 'sample',
                                   'page': digest(page), 'key': digest(key)}
            row = {'pair': 1, 'choice': 'equal', 'displayedSteps': 6, 'skipped': 0, 'distinct': 3,
                   'loops': [{'side': c, 'steps': 3, 'missed': 0} for c in 'AB'], 'issues': [[], []]}
            payload = {'id': spec['id'], 'pairs': spec['order'],
                       'answers': [dict(row, pair=n+1) for n in range(6)]}
            path = self.root / (code + '.json')
            path.write_text(json.dumps(payload))
            self.files.append(path)
        receipt = private / 'receipt.json'
        receipt.write_text(json.dumps(proof))
        self.receipt = digest(receipt)

    def test_complete_and_pixel_integrity(self):
        with self.assertRaisesRegex(ValueError, 'wrong review receipt'):
            decode(self.root, 'other', self.files)
        result = decode(self.root, self.receipt, self.files[::-1])
        self.assertEqual(len(result['sets']), 2)
        for group in result['sets'].values():
            self.assertEqual(len(group['choices']), 6)
            self.assertTrue(all(row['choice'] == 'no preference' for row in group['choices']))
        track = self.root / 'view/set-02/track-1'
        shutil.copy(track / '00001.png', track / '00000.png')
        with self.assertRaisesRegex(ValueError, 'RGB decode'):
            decode(self.root, self.receipt, self.files)

    def test_reject_before_opening_answer_keys(self):
        # Remove even the private receipt. An incomplete submission must
        # fail on the neutral material before touching that directory.
        shutil.rmtree(self.root / 'private')
        with self.assertRaisesRegex(ValueError, 'every completed'):
            decode(self.root, self.receipt, self.files[:1])
        with self.assertRaisesRegex(ValueError, 'duplicate ballot'):
            decode(self.root, self.receipt, self.files[:1]*2)
        original = json.loads(self.files[-1].read_text())
        for field, bad, message in (('choice', 'unknown', 'choice'), ('loops', [], 'separate passes')):
            payload = deepcopy(original)
            payload['answers'][-1][field] = bad
            self.files[-1].write_text(json.dumps(payload))
            with self.assertRaisesRegex(ValueError, message):
                decode(self.root, self.receipt, self.files)


if __name__ == '__main__':
    unittest.main()
