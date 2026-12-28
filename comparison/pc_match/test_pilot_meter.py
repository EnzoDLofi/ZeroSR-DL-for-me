"""Test the balanced public pilot plan with synthetic logs and counter readings only."""
from contextlib import nullcontext, redirect_stdout
from copy import deepcopy
from io import StringIO
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent / 'longshot'))
import pilot_meter as meter


class PilotMeterTests(unittest.TestCase):
    def test_baseline_requires_source_or_an_exact_archive(self):
        base = {k: 1 for k in ('compiler', 'source_sha256', 'sdk_sha256', 'build_script', 'zero_options')}
        base['bin_sha256'] = {'zero': 'off', 'station': 'x'}
        current = {**base, 'bin_sha256': {'zero': 'trial', 'station': 'x'}}
        self.assertEqual(meter.baseline_type(base, current, 'prior', True), 'disabled')
        self.assertEqual(meter.baseline_type(base, current, 'off', False), 'archived')
        with self.assertRaisesRegex(ValueError, 'distinct'):
            meter.baseline_type(base, current, 'prior', False)
        current['source_sha256'] = 2
        with self.assertRaisesRegex(ValueError, 'source'):
            meter.baseline_type(base, current, 'prior', True)

    def test_inconsistent_span(self):
        observation = dict(begin_ns=10, end_ns=5000, elapsed_ns=4990, gpu_us=[1.])
        meter.span_check(observation, {'before': {'time_ns': 9}, 'after': {'time_ns': 5001}})
        with self.assertRaisesRegex(ValueError, 'clock'):
            meter.span_check(observation, {'before': {'time_ns': 11}, 'after': {'time_ns': 5001}})

    def test_full_synthetic_meter(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name).resolve()
        args = SimpleNamespace(**{name: root / name for name in
                                ('archive', 'baseline', 'trial', 'public', 'bin', 'dlss', 'fsr4', 'output')})
        clip = SimpleNamespace(frames=24)
        proof = {'candidate': {'post_motion': True, 'pilot': {'enhanced': 14}}, 'baseline': 'disabled',
                 'workers': {'trial': 'trial'}, 'gpu': 'mock'}
        values = dict(provider='fake', grid='any', sharp=0, temporal=True, recenter_option=False,
                      verdict=[0]*24, locked_total=[max(0, t-6) for t in range(24)], voted=0)

        def arm(key):
            if key in meter.ARMS[:2]:
                return dict(**values, gpu_us=[125 if key == 'trial' else 100]*24, rgba_sha256=key)
            return dict(camera='reversed-finite per-frame', signals='all reactive 0',
                        gpu_us=[150]*24, rgba_sha256=key)

        expected = {'trial': arm('trial'), **{k: dict(**arm(k), confirmed=[k]) for k in meter.ARMS[2:]}}

        def check(_):
            return clip, deepcopy(expected), proof

        count = [0]

        def now():
            count[0] += 10_000_000
            return count[0]

        def reading():
            stamp = now()
            return dict(time_ns=stamp, gpu_name='mock', gpu_index=0, nvml_devices=1, gpu_mj=stamp//10000,
                        packages={}, driver='test', graphics_mhz=100, gpu_utilization_pct=33,
                        graphics_clients=True, compute_clients=False)

        started = []

        def launch(output, command):
            key = command[0]
            started.append(key)
            output.mkdir()
            lines = []
            for t, us in enumerate(arm(key)['gpu_us']):
                lines.append(f'{t} {t%4} 0 {values["locked_total"][t]} {us}' if key in meter.ARMS[:2]
                             else f'frame {t} {us} {int(t==0)}')
            (output / 'stdout.txt').write_text('\n'.join(lines) + '\n')
            (output / 'stderr.txt').write_text('post_motion=1\npost_motion_sources=14\n' if key == 'trial' else '')
            (output / 'out.rgba').touch()

        def zero(worker, clip, source, folder, temporal, *, execute):
            self.assertTrue(temporal)
            self.assertEqual(source, args.archive / 'pilot')
            execute(folder, [worker.name])
            return arm(worker.name)

        def vendor(worker, name, library, clip, source, folder, *, execute):
            self.assertEqual(source, args.archive / 'pilot')
            execute(folder, [name])
            return arm(name)

        with patch.object(meter, 'time', SimpleNamespace(monotonic_ns=now)), patch.object(meter, 'owner'), \
             patch.object(meter, 'check', check), patch.object(meter, 'counters', lambda _: nullcontext(reading)), \
             patch.object(meter, 'isolated', launch), patch.object(meter, 'run_zero', zero), \
             patch.object(meter, 'run_vendor', vendor), redirect_stdout(StringIO()):
            meter.run(args)
        self.assertEqual(started, [*meter.ARMS, *sum(meter.ORDER, [])])
        self.assertFalse(list(args.output.rglob('out.rgba')))
        index = json.loads((args.output / 'index.json').read_text())
        self.assertEqual(index, meter.results(args.output))
        self.assertFalse(index['attributed'])
        self.assertEqual(index['controls']['trial'], {'enhanced': 14, 'locked': 17})
        self.assertEqual(index['ratios']['baseline']['late']['median'], 1.25)
        self.assertAlmostEqual(index['isolated_process_seconds'], .16)
        log = args.output / 'timing/2-trial/stderr.txt'
        log.write_text(log.read_text().replace('14', '13'))
        with self.assertRaisesRegex(ValueError, 'logs'):
            meter.results(args.output)
