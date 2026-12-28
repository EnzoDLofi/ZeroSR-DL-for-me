"""The camera, scale, mip bias and vendor inputs are fixed before an evaluation."""
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from walks import run, schedule


class WalkTests(unittest.TestCase):
    def setUp(self):
        self.args = SimpleNamespace(output=Path('o'), bin=Path('b'), dlss='dl', fsr4='ff', phase=Path('ph'),
                                    previous=None, proof=None, cycles=None, retain=False)

    def test_fresh(self):
        args = self.args
        commands = dict(schedule(args))
        self.assertEqual(list(commands), ['960x540', '1280x720', '1600x900', '1920x1080'])
        for name, cmd in commands.items():
            self.assertIn(name, cmd)
            self.assertIn('7351', cmd)
            self.assertIn('256', cmd)
            self.assertEqual(cmd[cmd.index('--bias')+1], '0')
            self.assertEqual(cmd[cmd.index('--hud')+1], 'blink')
            self.assertIn('dlss-rgss', cmd)
            self.assertIn('fsr4-rgss', cmd)
            self.assertNotIn('--retain', cmd)
        args.retain = True
        self.assertTrue(all('--retain' in cmd for _, cmd in schedule(args)))

    @patch.dict('os.environ', THOR_JOBS='1')
    def test_only_needs_a_known_predecessor(self):
        args = self.args
        args.only = '1600x900'
        with self.assertRaisesRegex(ValueError, 'subset'):
            run(args)
        args.previous = Path('source')
        args.proof = Path('verified')
        args.dlss = args.fsr4 = None
        args.cycles = Path('cache')
        args.only = '1920x1080'
        with self.assertRaisesRegex(ValueError, 'subset'):
            run(args)

    def test_paired(self):
        args = self.args
        args.previous = Path('source')
        with self.assertRaisesRegex(ValueError, 'receipt'):
            list(schedule(args))
        args.proof = Path('verified')
        with self.assertRaisesRegex(ValueError, 'candidate'):
            list(schedule(args))
        args.dlss = args.fsr4 = None
        args.cycles = Path('cache')
        commands = dict(schedule(args))
        self.assertEqual(len(commands), 3)
        for name, cmd in commands.items():
            self.assertIn('cache/' + name, cmd)
            self.assertIn('source/' + name + '/report.json', cmd)
            self.assertIn('18121', cmd)
            self.assertIn('hidden', cmd)
            self.assertIn('16', cmd)
            self.assertNotIn('--dlss', cmd)
            self.assertNotIn('--fsr4', cmd)
            self.assertIn('--phase-matched', cmd)
            self.assertIn('--skip-native', cmd)
            self.assertEqual(cmd[-4:], ['--patterns', 'rgss', '--pack', 'zero-accum'])


if __name__ == '__main__':
    unittest.main()
