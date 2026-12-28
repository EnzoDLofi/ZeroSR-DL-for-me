"""Check local blind pair construction without a GPU or any vendor libraries."""
from copy import deepcopy
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

import ballot
from build import digest
import review
from streams import pack


class BlindReviewTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.a, self.b = (self.folder / name for name in ('old', 'new'))
        self.p = self.folder / 'set'
        self.key = self.folder / 'set-key.json'
        for i, folder in enumerate((self.a, self.b)):
            folder.mkdir()
            report = {'settings': {'display': [64, 64], 'frames': 3, 'fps': 30},
                      'sources': {'rgss': [{'files': {'ledger.txt': 'match'}}]},
                      'textures': 'abc', 'reference': {'truth.rgba': 'fixed'},
                      'complete': True, 'results': {}}
            if i:
                report['previous_report_sha256'] = digest(self.a / 'report.json')
            for j, arm in enumerate(('zero-accum', 'dlss-rgss', 'fsr4-rgss')):
                path = folder / (arm + '.rgba')
                path.write_bytes(b''.join(bytes([f, 40*i + 20, 80*j, 255]) * 4096 for f in range(3)))
                report['results'][arm] = {'sha256': digest(path)}
            (folder / 'report.json').write_text(json.dumps(report))

    @unittest.skipUnless(shutil.which('ffmpeg'), 'FFmpeg required')
    def test_lossless_duel_and_local_key(self):
        review.build(self.a, self.p, 5, self.b)
        key = json.loads(self.key.read_text())
        self.assertEqual(len(list(self.p.glob('*/*.png'))), 6)
        self.assertEqual(self.key.stat().st_mode & 0o077, 0)
        html = (self.p / 'index.html').read_text()
        self.assertIn(key['id'], html)
        for name in ('baseline', 'candidate', 'zero-accum', 'dlss-rgss', 'fsr4-rgss'):
            self.assertNotIn(name, html)
        self.assertEqual(set(key['pairs'][0]), {'baseline', 'candidate'})
        payload = {'id': key['id'], 'pairs': key['order'], 'answers': [
            {'pair': 1, 'choice': 'B', 'skipped': 0, 'displayedSteps': 6, 'distinct': 3,
             'loops': [{'side': side, 'steps': 3, 'missed': 0} for side in 'AB'],
             'issues': [['Shimmer'], []]}]}
        result, = ballot.read_votes(key, payload)
        self.assertEqual(result['choice'], key['pairs'][0][1])
        self.assertFalse(result['repeat_viewing'])
        self.assertEqual(result['issues'][result['A']], ['Shimmer'])
        broken = deepcopy(payload)
        broken['answers'][0]['loops'][0]['missed'] = 1
        with self.assertRaisesRegex(ValueError, 'separate passes'):
            ballot.read_votes(key, broken)
        broken = deepcopy(payload)
        broken['answers'][0]['issues'][1] = ['unknown']
        with self.assertRaisesRegex(ValueError, 'defects'):
            ballot.read_votes(key, broken)
        payload['answers'][0]['skipped'] = 1
        self.assertFalse(ballot.read_votes(key, payload)[0]['repeat_viewing'])
        legacy = dict(key)
        del legacy['viewing']
        self.assertTrue(ballot.read_votes(legacy, payload)[0]['repeat_viewing'])
        payload['answers'].clear()
        with self.assertRaisesRegex(ValueError, 'incomplete review'):
            ballot.read_votes(key, payload)
        payload['id'] = 'other'
        with self.assertRaisesRegex(ValueError, 'different review'):
            ballot.read_votes(key, payload)

    @unittest.skipUnless(shutil.which('node'), 'JavaScript runtime required')
    @mock.patch('review.encode', return_value='test')
    def test_interrupted_view_needs_two_new_loops(self, _):
        review.build(self.a, self.p, 5, self.b)
        content = (self.p / 'index.html').read_text().split('<script>')[1].split('</script>')[0]
        # Deterministic animation clock. No actual clips or votes leave this process.
        bootstrap = """
        const assert = require('node:assert/strict');
        function elem(){return {append(){},setAttribute(){},getContext(){return {drawImage(){}}}}}
        const elements={};
        const document={getElementById(id){return elements[id]??=elem()},createElement:elem,
                        querySelector:elem,querySelectorAll(){return [elem(),elem(),elem()]}};
        class Image{async decode(){}}
        const performance={now(){return 0}};
        function requestAnimationFrame(){}
        function cancelAnimationFrame(){}
        """
        check = """
        setImmediate(()=>{
          assert(ready && mode==='a' && votes[0].disabled);
          for(const n of [1,3,4,5]) tick((n+.05)*1000/scene.fps);
          assert.equal(drops,1);
          assert(!loops.length && votes[0].disabled);
          tick(201);
          assert(mode==='b' && votes[0].disabled);
          vote('A');
          assert.equal(answers.length,0);
          for(const n of [7,8,9]) tick((n+.05)*1000/scene.fps);
          assert(mode==='split' && !votes[0].disabled);
          issues[1][0].checked=true;
          vote('equal');
          assert(!get("save").hidden);
          console.log(JSON.stringify({id:scene.id,pairs:scene.pairs,answers}));
        });
        """
        raw = subprocess.check_output(['node', '-e', bootstrap + content + check], text=True)
        result, = ballot.read_votes(json.loads(self.key.read_text()), json.loads(raw))
        self.assertEqual(result['issues'][result['B']], ['Shimmer'])
        self.assertEqual(result['skipped'], 1)
        self.assertFalse(result['repeat_viewing'])

    @unittest.skipUnless(shutil.which('ffmpeg'), 'FFmpeg required')
    def test_four_tracks_and_separate_key(self):
        files = sorted(self.a.glob('*.rgba')) + [self.b / 'zero-accum.rgba']
        tracks = [(f'hidden{i}', path, 'report', {'sha256': digest(path)})
                  for i, path in enumerate(files)]
        setup = {'display': [64, 64], 'frames': 3, 'fps': 30}
        with self.assertRaisesRegex(ValueError, 'inside review'):
            review.build_tracks(self.p, 15, setup, tracks, key=self.p / 'key.json')
        private = self.folder / 'private'
        private.mkdir()
        key = private / 'labels.json'
        review.build_tracks(self.p, 15, setup, tracks, key=key)
        self.assertFalse(self.key.exists())
        self.assertNotIn('hidden0', (self.p / 'index.html').read_text())
        answers = json.loads(key.read_text())
        self.assertEqual(len({frozenset(c) for c in answers['pairs']}), 6)
        self.assertEqual(len(list(self.p.glob('*/*.png'))), 12)

    @unittest.skipUnless(shutil.which('ffmpeg') and shutil.which('zstd'), 'FFmpeg and zstd required')
    def test_verified_packed_stream(self):
        path = self.b / 'zero-accum.rgba'
        archive = self.b / 'zero-accum.rgba.zst'
        report = self.b / 'report.json'
        data = json.loads(report.read_text())
        result = data['results']['zero-accum']
        result['packed_sha256'] = pack(path, archive, result['sha256'])
        report.write_text(json.dumps(data))
        path.unlink()
        review.build(self.a, self.p, 7, self.b)
        self.assertEqual(len(list(self.p.glob('*/*.png'))), 6)
        archive.write_bytes(b'bad')
        with self.assertRaisesRegex(ValueError, 'changed packed stream'):
            review.build(self.a, self.folder / 'reject', 7, self.b)
        self.assertFalse((self.folder / 'reject').exists())

    @mock.patch('review.encode', return_value='test')
    def test_three_distinct_pairs_and_seed(self, _):
        review.build(self.a, self.p, 42)
        review.build(self.a, self.folder / 'duplicate', 42)
        key = json.loads(self.key.read_text())
        self.assertEqual(key, json.loads((self.folder / 'duplicate-key.json').read_text()))
        self.assertEqual(len({frozenset(pair) for pair in key['pairs']}), 3)
        review.build(self.a, self.folder / 'new-seed', 41)
        self.assertNotEqual(key['id'], json.loads((self.folder / 'new-seed-key.json').read_text())['id'])

    def test_unpaired_sources_and_corrupt_pictures(self):
        report = self.b / 'report.json'
        original = json.loads(report.read_text())
        for field in ('previous_report_sha256', 'settings', 'reference', 'textures', 'sources'):
            data = deepcopy(original)
            data[field] = {'rgss': 'different'}
            report.write_text(json.dumps(data))
            with self.assertRaisesRegex(ValueError, 'candidate'):
                review.build(self.a, self.p, 7, self.b)
        report.write_text(json.dumps(original))
        (self.b / 'zero-accum.rgba').write_bytes(bytes(64 * 64 * 3 * 4))
        with self.assertRaisesRegex(ValueError, 'changed stream'):
            review.build(self.a, self.p, 7, self.b)
        self.assertFalse(self.p.exists())


if __name__ == '__main__':
    unittest.main()
