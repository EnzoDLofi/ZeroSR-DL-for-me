"""Controller pairing must reject changed inputs and incomplete evidence."""
from argparse import ArgumentTypeError
from copy import deepcopy
import unittest

from controllers import compare_input, cycle_rows, variant
from phase import HEADER


class ControllerTests(unittest.TestCase):
    def test_matching_predecessor(self):
        original = dict(settings={'fps': 30}, sources={'rgss': [{'files': {'ledger': 'same'}}]},
                        results={'zero-accum': 'image'}, reference={'ref': 'fixed'}, report_sha256='control')
        replay = deepcopy(original)
        replay.update(complete=True, previous_report_sha256='control',
                      results={'zero-accum': dict(sha256='image', segments=[dict(
                          temporal=True, grid='any', sharp=0., recenter_option=False,
                          provider='ZeroSR chain_replay')])})
        compare_input(replay, original, True)
        replay['results']['zero-accum']['sha256'] = 'different'
        compare_input(replay, original, False)
        with self.assertRaisesRegex(ValueError, 'control differs'):
            compare_input(replay, original, True)
        replay['sources']['rgss'][0]['files']['ledger'] = 'shift'
        with self.assertRaisesRegex(ValueError, 'different controller input'):
            compare_input(replay, original, False)

    def test_unique_measurements(self):
        values = dict.fromkeys(HEADER, 0)
        values.update(arm='zero-accum', group='all', contrast='raw')
        raw = [values[k] for k in HEADER]
        self.assertIn(('all', 'raw'), cycle_rows({'cycles': [raw]}))
        with self.assertRaisesRegex(ValueError, 'invalid cycle row'):
            cycle_rows({'cycles': [raw, raw]})
        with self.assertRaisesRegex(ValueError, 'missing raw'):
            cycle_rows({'cycles': []})
        with self.assertRaises(ArgumentTypeError):
            variant('control=folder')


if __name__ == '__main__':
    unittest.main()
