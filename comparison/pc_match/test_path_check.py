"""Input isolation, control identity and replay integrity without a GPU."""
from copy import deepcopy
import json
import tempfile
import unittest
from unittest.mock import patch

import path_check as pc
import transition_summary as ts


class PathChecks(unittest.TestCase):
    def test_control_set(self):
        cases = json.loads((pc.ARCHIVE / 'provenance.json').read_text())['captures']
        pc.check_controls(cases)
        for key in ('motion.rg16f', 'source.txt', 'depth.r32f', 'ledger.txt', 'in.rgba'):
            bad = deepcopy(cases)
            wrong = bad['pan-soft']['sources']['off'][0]['files']
            wrong[key] = ('bad' if key != 'in.rgba' else
                          cases['pan-taa']['sources']['off'][0]['files'][key])
            with self.assertRaises(ValueError):
                pc.check_controls(bad)
        cases['pan-grain']['settings']['seed'] += 1
        with self.assertRaisesRegex(ValueError, 'target'):
            pc.check_controls(cases)

    def test_workers_and_temporal_trace(self):
        source = {'zero': {'compositor': 'a'}, 'zero-drs': {'compositor': 'a', 'live_replay.h': 'b'}}
        build = {'source_sha256': source, 'bin_sha256': dict(station=1, metrics=2, recenter=3)}
        pc.verify_sources(build, build)
        source['zero']['compositor'] = 'changed'
        with self.assertRaisesRegex(ValueError, 'unpaired'):
            pc.verify_sources(build, build)
        fixed = dict.fromkeys(pc.COMPARE, 'same')
        pc.same_result(fixed, dict(fixed, gpu_us='different', record_us='different'))
        for k in pc.COMPARE:
            with self.assertRaisesRegex(ValueError, k):
                pc.same_result(fixed, {**fixed, k: 'changed'})

    def test_pairing_and_source_mutations(self):
        with tempfile.TemporaryDirectory() as scratch:
            folder = pc.Path(scratch)
            pair = {'zero': {'compositor': 'a'}, 'zero-drs': {'compositor': 'a', 'live_replay.h': 'b'}}
            report = dict(complete=True, previous_sha256='p', settings={}, renderer='a', driver='b',
                          reference_frames=['c'], reference='d', sources={'off': [], 'rgss': []},
                          arms={'hold-zero-rgss': {'sha256': 'abc'}},
                          build={'source_sha256': pair, 'bin_sha256': dict(metrics='y', station='z')})
            original = deepcopy(report)
            original['arms']['native'] = {}

            def run():
                pc.save(folder / 'report.json', report)
                records = []
                ts.candidate('drs', folder, original, 'p', records)
                return records

            def rows(case, data, root, records):
                records.append([case, 'hold-zero-rgss'])

            with patch.object(ts, 'tables', rows):
                self.assertEqual(run(), [['drs', 'hold-candidate-rgss']])
                for key in ('reference_frames', 'sources', 'arms', 'previous_sha256'):
                    old = report[key]
                    report[key] = 'different'
                    with self.assertRaises(ValueError):
                        run()
                    report[key] = old
                pair['zero']['compositor'] = 'changed'
                with self.assertRaisesRegex(ValueError, 'indexed'):
                    run()


if __name__ == '__main__':
    unittest.main()
