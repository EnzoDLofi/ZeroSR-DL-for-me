"""Aggregation checks independent of SDKs and source images."""
import unittest
from copy import deepcopy
import math

from station_checks import check_controls, validate, windows
from summarize import ci6, paired


class ReportTests(unittest.TestCase):
    def test_case_bootstrap(self):
        self.assertEqual(ci6([4] * 6), [4., 4.])
        lo, hi = ci6([-2, -1, 0, 0, 1, 2])
        self.assertGreater(hi, 0)
        self.assertEqual(lo, -hi)
        with self.assertRaisesRegex(ValueError, 'six'):
            ci6([1, 2, 3])

    def test_no_partial_primary_score(self):
        with self.assertRaisesRegex(ValueError, 'missing primary'):
            paired({})

    def test_station_assignment(self):
        with self.assertRaisesRegex(ValueError, 'six paths'):
            validate({}, 0)
        labels = ('shifted', 'post', 'grain', 'soft', 'taa', 'native', 'amd', 'hidden', 'glass', 'sparks')
        base = {'reference': {'truth.rgba': 'truth'}, 'sources': {}}
        for pattern in ('rgss', 'off'):
            entry = {n: 'same' for n in ('ledger.txt', 'source.txt', 'depth.r32f', 'motion.rg16f',
                                         'in.rgba', 'reactive.r8')}
            base['sources'][pattern] = [{'files': entry}]
        runs = {'station-pan': base}
        for suffix in labels:
            sample = runs['pan-' + suffix] = deepcopy(base)
            for pattern in ('rgss', 'off'):
                files = sample['sources'][pattern][0]['files']
                if suffix != 'shifted' or pattern == 'rgss':
                    files['in.rgba'] = 'other'
                if suffix in ('glass', 'sparks'):
                    sample['reference']['truth.rgba'] = 'new effect'
                    files['reactive.r8'] = 'alpha'
        check_controls(runs)
        runs['pan-hidden']['sources']['rgss'][0]['files']['ledger.txt'] = 'wrong'
        with self.assertRaisesRegex(ValueError, 'post inputs'):
            check_controls(runs)
        runs['pan-taa']['reference']['truth.rgba'] = 'missing'
        with self.assertRaisesRegex(ValueError, 'different reference'):
            check_controls(runs)

    def test_station_recovery_windows(self):
        frames = [dict(pixels=20, mae=1., severe=1, tracked=0 if i in (0, 12) else 10,
                       rgb_rmse=2., flicker=None if i in (0, 12) else 4.) for i in range(24)]
        result = {'per_frame': frames, 'segments': [{'locked_total': [max(0, i-6) for i in range(24)]}]}
        rows = list(windows({'station-cut': {'results': {'zero-accum': result}}}))
        self.assertEqual([r[-1] for r in rows], [0, 5, 1, 3, 8])
        self.assertEqual([r[-2] for r in rows], [4., 4., None, 4., 4.])
        self.assertAlmostEqual(rows[0][5], 20*math.log10(255./2.))
        self.assertEqual(rows[4][6], 50000.)


if __name__ == '__main__':
    unittest.main()
