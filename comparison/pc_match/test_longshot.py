"""Standalone, synthetic regressions. Never run the installed renderer."""
import csv
import json
import os
import sys
import tempfile
import unittest
from itertools import pairwise
from pathlib import Path
from types import SimpleNamespace

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / 'longshot'))
from blind import identities
from clips import RGSS, Clip
from compare import command, evaluate
from inside import preflight
from instrument import digest
from isolated import BUILDER, DIAGNOSTIC, PIN, RUNTIME, inside_env, sandbox
from pack import verify_run
from score_zero import confidence
from timing import ARMS, order, summary, validate


def sequence(folder, shift, bad_depth=False):
    clip = Clip(64, 64, 96, 96, 10, 60, 'off')
    with (folder / 'source.txt').open('x') as f:
        print('ZERO_PC_2 64 64 96 96 10 60', file=f)
        for t in range(10):
            print(t, *RGSS[t % 4], int(t == 0), .05, 500, 1.2, file=f)
    video = np.empty((10, 96, 96, 4), np.uint8)
    for t in range(10):
        video[t] = np.clip(np.arange(96)[None, :, None]*2 - t*shift*2, 0, 255)
        video[t, :, :, 3] = 255
    flow = np.zeros((10, 64, 64, 2), '<f2')
    flow[:, :, :, 0] = -shift * 64 / 96
    flow.tofile(folder / 'motion.rg16f')
    z = np.full((10, 64, 64), .5, '<f4')
    if bad_depth:
        z[1::2, :, :32] = .2
    z.tofile(folder / 'depth.r32f')
    video.tofile(folder / 'active.rgba')
    video[1::2, :, :, :3] += 24
    video.tofile(folder / 'pulsing.rgba')
    return clip


class PrivateTests(unittest.TestCase):
    def test_pilot_receipt(self):
        path = HERE / 'evidence/longshot/pilot.json'
        self.assertEqual(digest(path), '9afba27bda0e495471b5844bf5c7f0f7a30ac2dff2fb82bbdbc19a957f86df8e')
        self.assertNotIn('/', path.read_text())
        data = json.loads(path.read_text())
        self.assertIsNone(data['truth'])
        self.assertEqual(data['runtime_sha256']['dlss'], PIN[RUNTIME])
        self.assertTrue(data['active_runtime'] and data['graceful'] and data['read_only'])
        self.assertEqual(data['controller']['locked_frames'], 17)
        self.assertEqual(data['repeats'], 2)
        self.assertEqual({a['8']['all']['pixels'] for a in data['luma'].values()}, {11219198})
        self.assertAlmostEqual(data['luma']['zero']['8']['all']['temporal'], 2.560, delta=.0005)

    def test_timed_replays_match_pilot(self):
        path = HERE / 'evidence/longshot/timing.json'
        self.assertEqual(digest(path), '23137d9af5fca95ed0c508d1f8bad914c5cc36758d1757867c9cdc7c09d43ff7')
        self.assertNotIn('/', path.read_text())
        measurement = json.loads(path.read_text())
        pilot = path.with_name('pilot.json')
        outputs = json.loads(pilot.read_text())['output']
        self.assertEqual(measurement['receipt_sha256'], digest(pilot))
        self.assertTrue(measurement['complete'])
        self.assertFalse(measurement['attributed'])
        self.assertEqual(measurement['late_start'], 8)
        self.assertEqual(measurement['order'], order())
        self.assertEqual(measurement['dispatch_us'], summary(measurement['trials'], 24))
        for run in measurement['trials']:
            self.assertEqual(outputs[run['arm']], run['rgba_sha256'])
            self.assertGreater(run['worker_validation_ns'], sum(run['gpu_us'])*1000)
        energy = measurement['shared']
        self.assertEqual(energy['samples'], 32)
        self.assertEqual(energy['nvml_devices'], 1)
        self.assertAlmostEqual(energy['gpu_joules'], energy['gpu_watts']*energy['seconds'])

    def test_only_named_buffers(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d).resolve()
            for name in ('zero', 'in.rgba', 'ledger.txt', 'dlss', 'source.txt', 'depth.r32f',
                         'motion.rg16f', 'runtime'):
                (p / name).touch()
            zero = command(p, [p / 'zero', p / 'in.rgba', p / 'ledger.txt', 'out.rgba', 'temporal=1'])
            vendor = command(p, [p / 'dlss', p, 'out.rgba', p / 'runtime', 'all'])
            for cmd in (zero, vendor):
                self.assertIn('--unshare-all', cmd)
                self.assertIn('--clearenv', cmd)
                self.assertNotIn('/input/active.rgba', cmd)
                self.assertNotIn('/game', cmd)
            self.assertEqual([v for v in zero[:zero.index('--')] if str(v).startswith('/input/')],
                             ['/input/in.rgba', '/input/ledger.txt'])
            self.assertEqual([v for v in vendor[:vendor.index('--')] if str(v).startswith('/input/')],
                             ['/input/source.txt', '/input/in.rgba', '/input/motion.rg16f', '/input/depth.r32f'])

    def test_environment(self):
        args = SimpleNamespace(mode='probe', frames=24, skip=60, pattern='rgss',
                               output=Path('/out'), original=Path('/original'), tools=Path('/tools'),
                               builder=Path('/tool'), new_game=False)
        env = inside_env(args, 1)
        self.assertEqual((env['HOS_SANDBOX'], env['HOS_HEADLESS'], env['HOS_AUDIO']), ('strict', '1', '0'))
        self.assertNotIn('HOS_INPUT_SCRIPT', env)
        spec = sandbox(args, Path('/home/test/t.nup'), 1)
        self.assertNotIn('--dev-bind', spec)
        self.assertEqual(spec[spec.index('--bind'):spec.index('--bind')+3],
                         ['--bind', '/out/cache', '/game/cache'])
        self.assertEqual(spec.count('--bind'), 1)
        with self.assertRaisesRegex(RuntimeError, 'namespace'):
            preflight('probe', 1)
        args.mode, args.new_game, args.skip_story = 'take', True, True
        self.assertIn('16:PLUS', inside_env(args, 1)['HOS_INPUT_SCRIPT'])

    def test_review_ties_identity_to_reference(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d).resolve()
            data = {'truth': None, 'source': 'clip', 'complete': True, 'label': 'rgss', 'arms': {},
                    'clip': {'ow': 96, 'oh': 96, 'frames': 12, 'fps': 60}}
            keys = {}
            for arm in ('zero', 'dlss', 'fsr4'):
                (root / arm).mkdir()
                (root / arm / 'out.rgba').touch()
                keys[arm] = digest(root / arm / 'out.rgba')
                data['arms'][arm] = {'rgba_sha256': keys[arm]}
            report, receipt = root / 'report.json', root / 'take.json'
            report.write_text(json.dumps(data))
            info = {'active_runtime': True, 'graceful': True, 'report_sha256': digest(report),
                    'take_sha256': 'clip', 'pattern': 'rgss', 'output': keys}
            receipt.write_text(json.dumps(info))
            setup, paths = identities(root, receipt)
            self.assertEqual(setup['display'], [96, 96])
            self.assertEqual(len(paths), 3)
            trial = root / 'new'
            (trial / 'zero').mkdir(parents=True)
            (trial / 'zero/out.rgba').touch()
            (trial / 'report.json').write_text(json.dumps({
                'reference': digest(report), 'source': 'clip', 'truth': None,
                'candidate': {'rgba_sha256': digest(trial / 'zero/out.rgba')}}))
            self.assertEqual(len(identities(root, receipt, trial)[1]), 2)
            self.assertEqual([t[0] for t in identities(root, receipt, trial, four=True)[1]],
                             ['zero', 'dlss', 'fsr4', 'candidate'])
            with self.assertRaisesRegex(ValueError, 'four tracks'):
                identities(root, receipt, four=True)
            report.write_text(json.dumps({**data, 'source': 'other'}))
            with self.assertRaisesRegex(ValueError, 'different review'):
                identities(root, receipt)

    def test_dispatch_order_and_window(self):
        schedule = order()
        for row in (*schedule, *zip(*schedule, strict=True)):
            self.assertCountEqual(row, ARMS)
        seen = [(a, b) for row in schedule for a, b in pairwise(row)]
        self.assertCountEqual(seen, [(a, b) for a in ARMS for b in ARMS if a != b])
        runs = [{'arm': arm, 'gpu_us': [990]*8 + list(range(1, 17))} for row in schedule for arm in row]
        stats = summary(runs, 24)['zero']
        self.assertEqual(stats, {'n': 64, 'median': 8.5, 'p95_nearest_rank': 16, 'max': 16,
                                 'round_medians': [8.5]*4})
        with self.assertRaisesRegex(ValueError, 'reordered'):
            summary(runs[::-1], 24)
        with self.assertRaisesRegex(ValueError, 'short'):
            summary(runs, 20)

    def test_dispatch_requires_verified_equivalence(self):
        measured = {'temporal': True, 'recenter_option': False, 'rgba_sha256': 'a',
                    'locked_total': [0]*7 + list(range(1, 6)), 'gpu_us': [1]*12}
        base = {**measured, 'confirmed': ['a'], 'gpu_us': [2]*12}
        validate('zero', base, measured, 12)
        for delta in ({'rgba_sha256': 'b'}, {'gpu_us': [0]*12}, {'gpu_us': [float('nan')]*12},
                      {'locked_total': [0]*12}):
            with self.assertRaises(ValueError):
                validate('zero', base, {**measured, **delta}, 12)
        with self.assertRaisesRegex(ValueError, 'outside'):
            unlocked = {**measured, 'locked_total': [0]*12}
            validate('zero', {**unlocked, 'confirmed': ['a']}, unlocked, 12)
        with self.assertRaisesRegex(ValueError, 'vendor signals'):
            changed = {**measured, 'camera': 'fixed', 'signals': 'all reactive 0'}
            validate('dlss', {**changed, 'confirmed': ['a']}, changed, 12)

    def test_detector_support_is_separate_from_verdict(self):
        with tempfile.TemporaryDirectory() as d:
            votes = Path(d) / 'stdout.txt'
            votes.write_text('0 0 0 0 490\n7 3 0 1 500 0 0 0.00\n')
            self.assertIsNone(confidence(votes))
            with votes.open('a') as f:
                f.write('8 0 0 2 450 0 0 0.03\n9 1 0 3 451 0 1 72.05\n')
            data = confidence(votes)
            self.assertEqual(data['nonzero_vote'], 1)
            self.assertEqual(data['mean_winner_pct'], 36)
            self.assertAlmostEqual(data['mean_runner_up_pct'], 4)

    def test_provenance(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d)
            (p / 'cache').mkdir()
            outer = {'mode': 'take', 'code': 0, 'net_namespace': 'A', 'diagnostic': DIAGNOSTIC,
                     'runtime': PIN[RUNTIME], 'source_unchanged': True, 'builder': BUILDER}
            (p / 'outer.json').write_text(json.dumps(outer))
            inner = {'mode': 'take', 'code': 0, 'network': 'B', 'reason': 'captured', 'loopback_only': True,
                     'content_read_only': True, 'no_sessions': True, 'graceful': True, 'active_runtime': True}
            meta = p / 'cache/isolated.json'
            meta.write_text(json.dumps(inner))
            self.assertEqual(verify_run(p)[1], inner)
            for key, value in [('network', 'A'), ('code', 1), ('graceful', False),
                               ('active_runtime', False), ('reason', 'deadline')]:
                meta.write_text(json.dumps({**inner, key: value}))
                with self.assertRaisesRegex(ValueError, 'unverified'):
                    verify_run(p)

    @unittest.skipUnless(os.getenv('THOR_JOBS'), 'compiled metric test needs host_slots.py')
    def test_measured_motion(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d)
            clip = sequence(p, 3, bad_depth=True)
            record = evaluate(clip, p, {'live': p / 'active.rgba', 'pulse': p / 'pulsing.rgba'}, p)
            live, pulse = (record['luma'][a]['8'] for a in ('live', 'pulse'))
            self.assertIsNone(live['still'])
            self.assertEqual(live['all'], live['moving'])
            self.assertLess(live['all']['pixels'], 96*96*2*.55)
            self.assertLess(live['all']['temporal'], .001)
            self.assertEqual(pulse['moving']['p95'], 24)
            self.assertEqual(pulse['moving']['over16_ppm'], 1e6)
            self.assertAlmostEqual(pulse['all']['temporal'], 24., places=3)
            # Adjacent frames differ in coverage along the depth step. Only the
            # last odd frame differs from the live output in this late window.
            with (p / 'consistency.csv').open() as f:
                row = next(r for r in csv.DictReader(f) if r['arm'] == '1' and r['frame'] == '9'
                           and r['group'] == 'all')
            want = 24 * int(row['pixels']) / pulse['all']['pixels']
            self.assertAlmostEqual(pulse['all']['live'], want, places=3)


if __name__ == '__main__':
    unittest.main()
