import json
from pathlib import Path
import shutil
import tempfile
import unittest

from build import digest
import repeat_delta
import repeat_pan as chart

DATA = Path(__file__).parent / 'evidence'


class RepeatDeltaTests(unittest.TestCase):
    def test_ac_replay_and_counterexamples(self):
        rows, changes = repeat_delta.study(DATA / 'rw2', DATA / 'ac')
        self.assertEqual((len(rows), changes), (81, 68))
        by_key = {row[:4]: row[4:] for row in rows}
        broad = [q for k, q in by_key.items() if k[3] == 'flat']
        self.assertEqual(len(broad), 9)
        self.assertLess(max(max(q) for q in broad), 0)
        self.assertEqual(by_key['reverse', 455, 255, 'double'][-1], -205)
        self.assertEqual(by_key['matched', 512, 288, 'tilted'][-1], 561)
        self.assertEqual(by_key['matched', 512, 288, 'double'][-1], 267)

    def test_measured_aa_against_fixed_rw2(self):
        rows, changed = repeat_delta.study(DATA / 'rw2', DATA / 'aa')
        self.assertEqual(len(rows), len(chart.SIZES) * len(chart.SHOTS) * len(chart.REGIONS))
        self.assertEqual(changed, 56)
        broad = [r for r in rows if r[3] == 'flat']
        self.assertEqual(len(broad), 9)
        self.assertTrue(all(r[7] < 0 for r in broad))
        self.assertEqual(sum(r[5] > 0 for r in broad), 6)

    def test_bad_patch(self):
        index = json.loads((DATA / 'aa' / 'index.json').read_bytes())
        index['override']['diff'].pop()
        with self.assertRaisesRegex(ValueError, 'changed shader'):
            repeat_delta.shader_diff(index)

    def reject(self, change, message):
        with tempfile.TemporaryDirectory() as tmp:
            trial = Path(tmp) / 'trial'
            shutil.copytree(DATA / 'aa', trial)
            transfer = trial / 'transferred.json'
            data = json.loads(transfer.read_bytes())
            change(data)
            transfer.write_text(json.dumps(data))
            with self.assertRaisesRegex(ValueError, 'changed repeat artifact'):
                repeat_delta.study(DATA / 'rw2', trial)
            path = trial / 'index.json'
            index = json.loads(path.read_bytes())
            index['assets'][transfer.name] = digest(transfer)
            path.write_text(json.dumps(index))
            with self.assertRaisesRegex(ValueError, message):
                repeat_delta.study(DATA / 'rw2', trial)

    def test_public_image_does_not_match(self):
        def swap(d):
            d['receipts'][0]['outputs']['trial'] = d['receipts'][0]['outputs']['base']
        self.reject(swap, 'missing or changed replay')

    def test_wrong_worker(self):
        self.reject(lambda d: d['workers'].update(trial=d['instruments']['trial']),
                    'different public workers')

    def test_duplicated_support_change(self):
        def duplicate(d):
            changes = d['receipts'][0]['phase']['support_changes']
            changes.append(changes[-1])
        self.reject(duplicate, 'bad support trace')

    def test_extra_replay(self):
        self.reject(lambda d: d['receipts'].append(d['receipts'][-1]), 'extra replay')

    def test_motion_disabled(self):
        def change(d):
            d['receipts'][-1]['phase']['support_changes'] = [[18, '32', '24']]
        self.reject(change, 'changed support with motion disabled')


if __name__ == '__main__':
    unittest.main()
