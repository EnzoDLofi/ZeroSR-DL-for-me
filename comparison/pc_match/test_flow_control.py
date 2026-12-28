"""Offline checks for the diagnostic replay. No Vulkan driver or capture archive required."""
import json
import tempfile
import unittest
from pathlib import Path

import numpy as np

from flow_control import (ARMS, FIELDS, SR, Clip, check, prepare, replacement, state_flow,
                          substitute, validate)
from flow_report import digest, summarize, verify_arm, verify_rows


class FlowTests(unittest.TestCase):
    def setUp(self):
        self.base = np.zeros((1, 4, 2), '<f2')
        self.motion = np.zeros((3, 12, 2), '<f2')
        self.ids = np.ones((3, 12), '<u4')
        self.kinds = np.ones((3, 12), 'u1')

    def run_arm(self, name, last=None, kinds=None):
        return replacement(name, self.base, self.motion, self.ids, self.ids if last is None else last,
                           self.kinds, self.kinds if kinds is None else kinds)

    def test_disjoint_partition_uses_output_units(self):
        self.motion[1, 1::3, :] = [[1, 1], [-1.25, 0], [0, 2], [-2, 0]]
        field, total = self.run_arm('visible')
        small, near = self.run_arm('small')
        large, far = self.run_arm('large')
        self.assertEqual((total, near, far), (3, 1, 2))
        np.testing.assert_array_equal(field, small + large)
        np.testing.assert_array_equal(field[0, 2], [0, 0])  # outside
        np.testing.assert_array_equal(field[0, 1], np.array([-1.25, 0], '<f2'))

    def test_no_aliasing_across_class_or_object_boundaries(self):
        self.motion[1, 1::3, 0] = [1, 1, 1, 1]
        last = self.ids.copy()
        last[1, 2] = 27
        kinds = self.kinds.copy()
        kinds[1, 5] = 3
        self.base.fill(.125)
        field, total = self.run_arm('visible', last, kinds)
        self.assertEqual(total, 2)
        np.testing.assert_array_equal(field[0, :2], self.base[0, :2])
        np.testing.assert_array_equal(field[0, 2:, 0], [1, 1])

    def test_reject_nonfinite_outside_and_static_estimates(self):
        self.base[0, :, 0] = [1, 2, 3, .5]
        self.motion[1, 1::3, 0] = [np.inf, np.nan, -100, -1]
        field, n = self.run_arm('moving')
        self.assertEqual(n, 0)
        np.testing.assert_array_equal(field, self.base)
        self.assertEqual(self.run_arm('visible')[1], 1)
        with self.assertRaises(ValueError):
            self.run_arm('unknown')

    def test_requires_full_resolution_witness(self):
        self.motion = self.motion[:-1]
        with self.assertRaises(ValueError):
            self.run_arm('small')

    def test_copy_keeps_every_input_slot(self):
        clip = Clip(80, 64, 120, 96, 2, 30, 'rgss')
        offset = 5 * 4 * 32
        plane = 40 * 32 * 4
        data = np.zeros((2, offset + 3 * plane), 'u1')
        data[1, offset:offset+plane].view('<f2')[:] = .75
        with tempfile.TemporaryDirectory() as tmp:
            state = Path(tmp) / 'state'
            data.tofile(state)
            flow = state_flow(state, clip)
            self.assertEqual(flow.shape, (2, 32, 40, 2))
            self.assertFalse(flow[0].any())
            self.assertTrue((flow[1] == .75).all())
            del flow
            data[1, offset:offset+plane].view('<f2')[0] = np.nan
            data.tofile(state)
            with self.assertRaises(ValueError):
                state_flow(state, clip)
            data[:1].tofile(state)
            with self.assertRaises(ValueError):
                state_flow(state, clip)

    def test_validation_must_really_be_loaded(self):
        log = 'Inserted device layer "VK_LAYER_KHRONOS_validation"\n' + ''.join(
            f'state_frame {i} {i} {i%4} 1 {int(i>=7)} {int(i>=8)} {int(i>=10)}\n' for i in range(24))
        validate(log, False)
        validate(log + 'diagnostic_flow 14\n', True)
        for bad in (log.replace('Inserted', 'Requested'), log + 'SYNC-HAZARD', log + 'VUID-foo',
                    log.replace('frame 3 3', 'frame 3 4'), log + 'diagnostic_flow 14\n'):
            with self.assertRaises(ValueError):
                validate(bad, False)
        with self.assertRaises(ValueError):
            validate(log + 'diagnostic_flow 13\n', True)

    def test_controls_bind_image_state_and_score(self):
        values = {a: dict(display='a' if a in ARMS[:3] else a, state='b', rows='c', cells=4,
                          eligible=4 if a == 'visible' else 2, scores=dict.fromkeys(FIELDS, 1.)) for a in ARMS}
        self.assertEqual(check(values)['small']['psnr'], 0)
        values['large']['eligible'] = 1
        with self.assertRaises(ValueError):
            check(values)
        values['large']['eligible'] = 2
        for key in ('display', 'state', 'rows'):
            orig = values['copy'][key]
            values['copy'][key] = 'mismatch'
            with self.assertRaises(ValueError):
                check(values)
            values['copy'][key] = orig

    def test_public_receipt_rejects_partial_or_unwitnessed_substitutions(self):
        log = 'Inserted device layer "VK_LAYER_KHRONOS_validation"\n' + ''.join(
            f'state_frame {i} {i} {i%4} 1 {int(i>=7)} {int(i>=8)} {int(i>=10)}\n' for i in range(24))
        log += 'diagnostic_flow 14\n'
        item = dict(inserted=14, cells=56, eligible=0, plane='a'*64)
        clip = dict(iw=4, ih=4)
        verify_arm('copy', item, clip, log)
        for change in (dict(eligible=1), dict(cells=54), dict(plane=''), dict(inserted=13)):
            with self.assertRaises(ValueError):
                verify_arm('copy', {**item, **change}, clip, log)
        with self.assertRaises(ValueError):
            verify_arm('copy', item, clip, log + 'diagnostic_flow 14\n')

    def test_public_scores_rebuilt_from_paired_frames(self):
        frames = [dict(frame=i, stats=[[1]*17]*8 + [[8]*17], worst=[1., 0, 0],
                       trail=[[1, 1, 1]]*7) for i in range(24)]
        truth, clip = summarize(frames[12:]), dict(ow=4, oh=2)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'scores'
            def verify():
                path.write_text(''.join(json.dumps(f)+'\n' for f in frames))
                return verify_rows(path, dict(rows=digest(path), scores=truth), clip)
            self.assertEqual(verify(), truth)
            for change in (dict(frame=0), dict(stats=[[1]*17]*9), dict(trail=[]),
                           dict(worst=[9., 0, 0])):
                original = frames[-1]
                frames[-1] = {**original, **change}
                with self.assertRaises(ValueError):
                    verify()
                frames[-1] = original

    def test_header_exists_only_in_private_copy(self):
        with tempfile.TemporaryDirectory() as tmp:
            bench = prepare(Path(tmp), SR).parent
            self.assertIn('flow_intervention.h', (bench / 'chain_replay.c').read_text())
            self.assertNotIn('flow_intervention.h', (SR / 'temporal_bench/chain_replay.c').read_text())
        for bad in ('', 'twice twice'):
            with self.assertRaises(ValueError):
                substitute(bad, 'twice', 'once')


if __name__ == '__main__':
    unittest.main()
