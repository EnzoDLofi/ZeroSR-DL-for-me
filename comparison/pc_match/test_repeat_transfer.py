import json
from pathlib import Path
import tempfile
import unittest

import repeat_pan as chart
from repeat_transfer import cases, decisions, digest, trace


class TransferTests(unittest.TestCase):
    def setUp(self):
        self.rows = [f'{i} {i%4} 0 {max(0,i-6)} 101' + (' 0 0 0.00' if i >= 7 else '')
                     for i in range(chart.FRAMES)]
        self.counts = 'post_motion_sources=14\n'

    def test_acceptance_and_delivery(self):
        def parse(rows, counts, post=True):
            return trace('\n'.join(rows), counts, post, dict(locks=17, post=14 if post else 0))
        got = parse(self.rows, self.counts)
        self.assertEqual(got, parse([r.replace('101', '600') for r in self.rows], '', False))
        for rows in (self.rows[:-1], self.rows[::-1], self.rows[:6]+self.rows[7:]+self.rows[6:7],
                     self.rows[:-1]+['23 3 0 17 nan 0 0 0.00'],
                     self.rows[:-1]+['23 3 0 17 570']):
            with self.assertRaises(ValueError):
                parse(rows, self.counts)
        for counts in ('', 'post_motion_sources=13\n', self.counts * 2):
            with self.assertRaises(ValueError):
                parse(self.rows, counts)
        with self.assertRaises(ValueError):
            parse(self.rows, self.counts, False)

    def test_support_can_change_without_changing_the_vote(self):
        a = [['0', '0', '0', '0'], ['1', '1', '0', '1', '0', '0', '40.00']]
        b = [a[0], a[1][:-1]+['48.00']]
        self.assertEqual(decisions(a, b)['support_changes'], [[1, '40.00', '48.00']])
        b[1][-2] = '1'
        with self.assertRaisesRegex(ValueError, 'phase decisions'):
            decisions(a, b)

    def test_require_matching_controls(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)/'sample.json'
            data = dict(schema=1, program=digest(Path(chart.__file__)), workers=dict(base='a', trial='b'),
                        cases=[])
            for shot in chart.SHOTS:
                for size in chart.SIZES:
                    arm = dict(state='s', locks=17, post=0, output='image')
                    data['cases'].append(dict(shot=shot, size=size, post=False,
                                              arms=dict(base=arm, trial=arm.copy())))
            def read():
                root.write_text(json.dumps(data))
                return cases(root, False)
            self.assertEqual(len(read()['cases']), 9)
            last = data['cases'][-1]['arms']['trial']
            last['state'] = 'other'
            with self.assertRaisesRegex(ValueError, 'diagnostic state'):
                read()
            last['state'] = 's'
            last['output'] = 'changed'
            with self.assertRaisesRegex(ValueError, 'off control'):
                read()
            data['cases'].pop()
            with self.assertRaisesRegex(ValueError, 'incomplete'):
                read()
