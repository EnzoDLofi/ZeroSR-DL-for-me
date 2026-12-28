"""Geometry, exposure and sequence contracts, independent of GPU and SDKs."""
from collections import Counter
from dataclasses import replace
from pathlib import Path
import tempfile
import unittest

from clips import Clip
from transitions import SCHEDULES, labels, vendor_arms
from transition_workers import FOV, changes, checked, check_ffx, check_labels, pack


class Transitions(unittest.TestCase):
    def test_equivalent_work_and_no_restart(self):
        a, b = SCHEDULES['hold'], SCHEDULES['fast']
        self.assertEqual(Counter(a), Counter(b))
        self.assertEqual(changes(a), (0, 12, 24, 36))
        self.assertEqual(changes(b), tuple(range(48)))
        self.assertEqual([c.iw for c in checked(labels('drs', 'rgss'), a)][::12],
                         [1600, 1201, 960, 1600])
        arms = list(vendor_arms('drs', 'rgss'))
        self.assertEqual(len(arms), 8)
        for i in range(0, 8, 2):
            self.assertEqual(arms[i][1:3], arms[i+1][1:3])
            self.assertEqual(arms[i+1][3], {'reset': True})
            self.assertEqual(arms[i][3], {})

    def test_short_missing_and_different_geometry(self):
        with self.assertRaisesRegex(ValueError, 'geometry'):
            checked([], [])
        clips = labels('drs', 'off')
        a = SCHEDULES['hold']
        for slots in (a[:-1], [0]*len(a), [4] + a[1:]):
            with self.assertRaisesRegex(ValueError, 'schedule'):
                checked(clips, slots)
        for alt in (dict(fps=60), dict(iw=1700), dict(first=1), dict(pattern='rgss'),
                    dict(resets=(0, 24))):
            with self.assertRaisesRegex(ValueError, 'timelines'):
                checked([clips[0], replace(clips[1], **alt), clips[2]], a)

    def test_provider_jitter(self):
        for case, count in [('fixed', 11), ('odd', 20), ('half', 32)]:
            clip, = labels(case, 'ffx')
            self.assertEqual(clip.period, count)
            self.assertEqual(clip.offset(count), clip.offset(0))
            common, = labels(case, 'halton')
            for i in range(count):
                self.assertEqual(clip.offset(i), common.offset(i))
            if count != 32:
                self.assertNotEqual(clip.offset(count), common.offset(count))

    def test_worker_and_query_checks(self):
        clip = replace(labels('odd', 'ffx')[0], frames=2)
        lines = ['signals all reactive 1', 'plan 1 0 1 0']
        for i in range(2):
            x, y = clip.offset(i)
            lines += [f'jitter {i} 20 {x} {y}', f'size {i} 0 1201 675 {x} {y} {FOV}']
        check_labels(lines, [clip], [0, 0], False, True, False, FOV)
        for at, wrong in [(0, 'signals all reactive 0'), (1, 'plan 1 1 1 0'),
                          (2, lines[2].replace(' 20 ', ' 21 ')),
                          (5, lines[5].replace(' 1201 ', ' 1200 '))]:
            bad = lines.copy()
            bad[at] = wrong
            with self.assertRaises(ValueError):
                check_labels(bad, [clip], [0, 0], False, True, False, FOV)

    def test_sampled_shader_trace(self):
        log = ('[context] created exposure=automatic depth=inverted motion_resolution=render\n'
               '[dispatch] index=0 parameters render=1600x900 output_size=1920x1080 '
               'frame_time_ms=33.3333 pre_exposure=1 reset=1 jitter=-0.125,-0.375 mv_scale=1,1 '
               'vertical_fov_radians=0.827378\n'
               '[resource] dispatch=0 role=optional-mask backing_size=1600x900 reactive=1 transparency=0\n'
               '[resource] dispatch=0 role=exposure present=no\n'
               '[constants] dispatch=0 normalized_motion_scale=[0.000625,0.00111111]\n')
        args = (labels('fixed', 'rgss'), (0,), True, FOV, 1)
        self.assertEqual(check_ffx(log, *args), [0])
        for old, new in [('reactive=1', 'reactive=0'), ('reset=1', 'reset=0'), ('0.000625', '0.0006'),
                         ('1600x900', '1201x675'), ('present=no', 'present=yes'),
                         ('-0.375', '+0.375'), ('0.827378', '1'), ('mv_scale=1,1', 'mv_scale=0,0')]:
            with self.assertRaises(ValueError):
                check_ffx(log.replace(old, new), *args)

    def test_color_only_packet(self):
        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch)
            clip = Clip(64, 64, 128, 128, 1, 30, 'off')
            data = b'R' * (64*64*4)
            path = root / 'in.rgba'
            path.write_bytes(data)
            (root / 'depth.r32f').write_bytes(b'unrelated')
            pack([(clip, root)]*2, root / 'bundle')
            self.assertEqual(list((root / 'bundle').iterdir()), [root / 'bundle/in.rgba'])
            self.assertEqual((root / 'bundle/in.rgba').read_bytes(), data*2)
            path.write_bytes(data[:-1])
            with self.assertRaisesRegex(ValueError, 'color size'):
                pack([(clip, root)], root / 'short')


if __name__ == '__main__':
    unittest.main()
