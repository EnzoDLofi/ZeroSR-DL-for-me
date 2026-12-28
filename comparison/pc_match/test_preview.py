"""Strict checks for matched placement, negative controls and balanced timings."""
from collections import Counter
import csv
import json
import unittest

from build import HERE, digest
from clips import Clip
from paired_meter import ARMS, ORDER, summarize, validate_drift
from path_check import ARCHIVE
from preview import shifted, verify_pair


class GuardedPlacement(unittest.TestCase):
    def test_published_evidence(self):
        folder = HERE / 'evidence/placement'
        proof = json.loads((folder / 'provenance.json').read_text())
        self.assertEqual(proof['station'], digest(ARCHIVE / 'provenance.json'))
        self.assertEqual(proof['drs'], digest(HERE / 'evidence/transitions/provenance.json'))
        self.assertEqual(proof['first_abort']['drift'][1], 2151)
        static = json.loads((ARCHIVE / 'provenance.json').read_text())['captures']
        for key, run in proof['runs'].items():
            self.assertEqual(run['table'], digest(folder / (key + '.csv')))
            if key != 'baseline':
                self.assertEqual(run['workers'], proof['runs']['mc6']['workers'])
        self.assertEqual(proof['runs']['mc6']['cycles'], digest(folder / 'mc6-cycles.csv'))
        with (folder / 'baseline.csv').open() as file:
            rows = list(csv.DictReader(file))
        self.assertEqual(len(rows), 60)
        self.assertEqual(sum(int(r['indexed']) for r in rows), 40)
        for r in rows:
            self.assertEqual(r['display'], static[r['case']]['results'][r['arm']])
        startup = proof['runs']['startup']['cases']
        self.assertEqual(len(startup), 26)
        for item in startup.values():
            self.assertEqual(item['changed'], list(range(7)))
        resize = proof['runs']['resize']['cases']
        self.assertEqual(len(resize['hold']['changed']), 28)
        self.assertEqual(resize['fast']['changed'], [0])
        self.assertEqual(proof['timing'], digest(folder / 'timing.json'))
        timing = json.loads((folder / 'timing.json').read_text())
        self.assertEqual(timing['dispatch_us'], summarize(timing['runs']))
        self.assertFalse(timing['attributed'])
        for row in timing['runs']:
            validate_drift(row, timing['images'], timing['measure_drift'])
        self.assertEqual(sum('drift' in r for r in timing['runs']), 2)

    def test_control_sequences(self):
        clip = Clip(1280, 720, 1920, 1080, 24, 30, 'rgss')
        self.assertEqual(shifted(clip, 'matched'), clip)
        for i in range(clip.frames):
            self.assertEqual(shifted(clip, 'late').offset(i), clip.offset(i-1))
            self.assertEqual(shifted(clip, 'centered').offset(i), (0, 0))
        with self.assertRaises(ValueError):
            shifted(clip, 'missing')

    def test_decisions_cannot_change(self):
        off = dict(provider='Zero', grid='any', sharp=0, temporal=True, recenter_option=False,
                   verdict=[0, 0], locked_total=[0, 1], voted=1, rgba_sha256='original')
        on = dict(off, recenter_option=True, rgba_sha256='trial')
        self.assertEqual(verify_pair(off, on), [0, 1])
        for key in ('recenter_option', 'temporal', 'sharp', 'verdict', 'voted', 'locked_total'):
            with self.assertRaises(ValueError):
                verify_pair(off, {**on, key: None})

    def test_slot_and_predecessor_balance(self):
        for seq in [*ORDER, *zip(*ORDER, strict=True)]:
            self.assertEqual(Counter(seq), Counter(ARMS))
        pairs = Counter(p for seq in ORDER for p in zip(seq, seq[1:]))
        self.assertEqual(pairs, Counter((x, y) for x in ARMS for y in ARMS if x != y))
        runs = [dict(arm=arm, rgba=arm, gpu_us=list(range(1, 25))) for row in ORDER for arm in row]
        out = summarize(runs)
        for arm in ARMS:
            self.assertEqual(out[arm]['probe']['n'], 28)
            self.assertEqual(out[arm]['late']['n'], 48)
            self.assertEqual(out[arm]['late']['median'], 18.5)
        with self.assertRaisesRegex(ValueError, 'order'):
            summarize(runs[::-1])
        runs[0]['rgba'] = 'changed'
        with self.assertRaisesRegex(ValueError, 'Zero'):
            summarize(runs)

    def test_vendor_drift_requires_pixel_measurement(self):
        expected = dict.fromkeys(ARMS, 'original')
        row = dict(arm='fsr4', rgba='changed', drift=[1920*1080*24, 2500, 1000, .00015, 64, 1])
        validate_drift(row, expected, True)
        with self.assertRaisesRegex(ValueError, 'unmeasured'):
            validate_drift(row, expected, False)
        for update in (dict(drift=[1, 5, 0, .5, 10, 2]), dict(arm='trial'), dict(rgba='original')):
            with self.assertRaises(ValueError):
                validate_drift(dict(row, **update), expected, True)


if __name__ == '__main__':
    unittest.main()
