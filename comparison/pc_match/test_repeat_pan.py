from pathlib import Path
import unittest
from unittest import mock

import numpy as np

import repeat_pan as scene


class RepeatPanTests(unittest.TestCase):
    def test_coverage_on_both_sides_of_origin(self):
        x = np.array([-5., -4.5, -3., -.5, 0., .25, .5, 1.25, 2., 8.])
        a = scene.coverage(x, 4., 1., .5)
        np.testing.assert_allclose(a, [0., 0., .5, 0., .5, .75, 1., .25, 0., .5])
        np.testing.assert_allclose(scene.coverage(x, 4., 1., 4.), .25)

    def test_recurrence_is_spatial(self):
        size = scene.SIZES[0]
        for shot in ('matched', 'reverse'):
            first, second = (scene.draw(shot, size, k, True) for k in (4, 8))
            self.assertTrue(np.any(first[:28] != second[:28]))
            for group in range(1, 8):
                strip = slice(32*group + 8, 32*group + 24)
                self.assertTrue(np.array_equal(first[strip], second[strip]), (shot, strip))
        early, late = (scene.draw('drift', size, k, True) for k in (4, 8))
        self.assertTrue(np.any(early[72:88] != late[72:88]))

    def test_light_and_bias_observations_match(self):
        image = scene.draw('matched', scene.SIZES[0], 1, True)
        self.assertTrue(np.array_equal(image[200:216], image[232:248]))
        target = scene.draw('matched', scene.PANEL, 1, False)
        self.assertTrue(np.all(target[300:324, :, 0].astype(int) - target[348:372, :, 0] == 17))

    def test_error_transport_and_stationary_transitions(self):
        # A residual following the camera has zero registered change.
        t, x = np.arange(scene.FRAMES), np.arange(scene.PANEL[0])
        shape = scene.FRAMES, scene.PANEL[1], scene.PANEL[0], 4
        rgb = np.broadcast_to(((x + 8*t[:, None]) % 130).astype('u1')[:, None, :, None], shape)
        scores = scene.score(rgb, np.zeros(shape, 'u1'), 8)
        self.assertEqual(scores['slats']['change'], 0.)
        self.assertGreater(scores['slats']['severe'], 0)
        self.assertGreater(scores['light']['change'], 0.)
        scores = scene.score(rgb, rgb, -6)
        self.assertTrue(all(v == 0. for row in scores.values() for v in row.values()))

    def test_prevent_missing_or_reordered_sources(self):
        lines = [f'state_frame {i} {i} {i%4} 1 1 1 1' for i in range(scene.FRAMES)]
        program = mock.Mock()
        program.returncode = 0
        program.stdout = 'post_motion_sources=14\n'
        with mock.patch.object(scene.subprocess, 'run', return_value=program):
            for case in (lines[:-1], lines[::-1], [lines[1]] + lines[1:],
                         ['state_frame 0 0 0 1 1 0 1'] + lines[1:]):
                program.stderr = 'Inserted device layer "VK_LAYER_KHRONOS_validation"\n' + '\n'.join(case)
                with self.assertRaisesRegex(ValueError, 'accepted source'):
                    scene.replay(Path('zero'), Path('.'), scene.SIZES[0], True)
            program.stderr = 'Inserted device layer "VK_LAYER_KHRONOS_validation"\n' + '\n'.join(lines)
            with self.assertRaisesRegex(ValueError, 'enhanced frames'):
                scene.replay(Path('zero'), Path('.'), scene.SIZES[0], True)
            program.stdout = ''
            with self.assertRaisesRegex(ValueError, 'unexpected motion'):
                scene.replay(Path('zero'), Path('.'), scene.SIZES[0], False)


if __name__ == '__main__':
    unittest.main()
