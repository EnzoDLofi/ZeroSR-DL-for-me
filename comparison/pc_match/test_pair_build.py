"""A changing source tree must fail before either worker can be used."""
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import build
from clips import load_build


class WorkerBuild(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = root = Path(scratch.name).resolve()
        self.hook = root / 'compositor/jitter_sr_hook.h'
        for path in (self.hook, root / 'npu_sr/zsr_npu_proto.h', root / 'temporal_bench/build_chain.sh',
                     root / 'temporal_bench/chain_replay.c', root / 'temporal_bench/live_replay.h',
                     root / 'waylandcomp/src/pipeline.c'):
            path.parent.mkdir(exist_ok=True, parents=True)
            path.write_text('"recenter"')
        self.args = SimpleNamespace(output=root / 'bin', sr_source=root, chain=root, transitions=True,
                                    ngx=None, ffx=None, station=False, render=None, oracle=False,
                                    phase=False, zero=None)

    def compile(self, change=None):
        flags = []

        def launch(cmd, env, check):
            if cmd[0] == 'sh':
                self.assertEqual(cmd[1], self.root / 'temporal_bench/build_chain.sh')
                self.assertEqual(env['REPLAY_DRIVER'], '0')
                flags.append(env['LIVE_REPLAY'])
                cmd[-1].write_text(flags[-1])
                if change is not None:
                    change.write_text('inconsistent')
            else:
                cmd[cmd.index('-o') + 1].write_text('fixture')

        with patch.object(build.subprocess, 'run', launch), \
             patch.object(build.subprocess, 'check_output', return_value='c++'):
            build.build(self.args)
        return flags

    def test_common_source(self):
        self.assertEqual(self.compile(), ['0', '1'])
        report = load_build(self.args.output)
        self.assertEqual(report['zero_options'], ['recenter'])
        files = report['source_sha256']
        self.assertEqual(files['zero-drs'].pop('live_replay.h'),
                         build.digest(self.root / 'temporal_bench/live_replay.h'))
        self.assertEqual(files['zero'], files['zero-drs'])

    def test_change_during_build(self):
        with self.assertRaisesRegex(RuntimeError, 'changed'):
            self.compile(self.hook)
        self.assertFalse((self.args.output / 'build.json').exists())

    def test_missing_extended_ledger(self):
        (self.root / 'compositor/jitter_sequence.h').write_text('JITTER_IMAGE_LIMIT')
        with self.assertRaisesRegex(RuntimeError, 'layer/jitter_shm.h'):
            self.compile()
        self.assertFalse((self.args.output / 'build.json').exists())

    def test_bind_matching_extended_ledger(self):
        (self.root / 'compositor/jitter_sequence.h').write_text('JITTER_IMAGE_LIMIT')
        ledger = self.root / 'layer/jitter_shm.h'
        ledger.parent.mkdir()
        ledger.write_text('paired header')
        self.assertEqual(self.compile(), ['0', '1'])
        workers = load_build(self.args.output)['source_sha256']
        for name in ('zero', 'zero-drs'):
            self.assertEqual(workers[name]['ledger'], build.digest(ledger))

    def test_ledger_change_invalidates_both(self):
        ledger = self.root / 'layer/jitter_shm.h'
        ledger.parent.mkdir()
        ledger.write_text('first')
        with self.assertRaisesRegex(RuntimeError, 'changed'):
            self.compile(ledger)
        self.assertFalse((self.args.output / 'build.json').exists())


if __name__ == '__main__':
    unittest.main()
