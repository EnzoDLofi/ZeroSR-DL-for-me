"""Offline Cycles contract tests. Add --engine to render the tiny CPU fixture."""
import json
import shutil
import sys
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace

import numpy as np
from cycles_capture import (
    CASES,
    PATTERNS,
    Case,
    pack_case,
    restore,
    schedule,
    validate,
    validate_suite,
)
from run import check_reference

ENGINE = False


class LayoutTests(unittest.TestCase):
    def test_full_and_paired(self):
        case = SimpleNamespace(output=Path('out'), bin=Path('bin'), cases=list(CASES), previous=None,
                               cache=Path('cache'), dlss='dl', fsr4='fs', recenter=False, retain='turbine-pan')
        commands = dict(schedule(case))
        self.assertEqual(list(commands)[-1], 'turbine-pan')
        for name, cmd in commands.items():
            self.assertIn('cache/' + name, cmd)
            self.assertEqual('--diagnostics' in cmd, name != 'turbine-still')
            self.assertIn('768x432', cmd)
            self.assertIn('1152x648', cmd)
        case.previous = Path('out')
        with self.assertRaisesRegex(ValueError, 'no vendor paths'):
            list(schedule(case))
        case.dlss = case.fsr4 = None
        for name, cmd in schedule(case):
            self.assertIn('out/' + name + '/report.json', cmd)
            self.assertNotIn('--dlss', cmd)
            self.assertNotIn('--diagnostics', cmd)
        with self.assertRaisesRegex(ValueError, 'three complete'):
            validate_suite({})

    def test_render_and_restore(self):
        if not ENGINE:
            self.skipTest('pass --engine for the Blender fixture')
        case = Case('walk', 9, (256, 144), (384, 216), 4)
        with tempfile.TemporaryDirectory() as temp:
            parent = Path(temp)
            cache = parent / 'capture'
            pack_case(cache, case, Path(shutil.which('blender')))
            record = json.loads((cache / 'index.json').read_text())
            args = SimpleNamespace(cycles=cache, engine=record)
            for pattern in (*PATTERNS, 'native'):
                clip = case.clip(pattern)
                dest = parent / pattern
                dest.mkdir()
                native = pattern == 'native'
                restore(args, clip, dest, True, native)
                target = record['native' if native else 'reference']
                self.assertEqual(check_reference(dest, clip.ow * clip.oh * clip.frames), target)
                if not native:
                    self.assertEqual(clip.inspect(dest), record['sources'][pattern])
            mask = np.fromfile(parent / 'rgss' / 'id.bin', 'u1')
            self.assertEqual(set(mask), {1, 3, 4, 5})
            flow = np.fromfile(parent / 'rgss' / 'flow.bin', '<f2').reshape(4, -1, 2)
            self.assertFalse(flow[0].any())
            self.assertGreater(abs(flow[1:]).max(), 3)
            bad = deepcopy(record)
            bad['proofs']['off']['motion_y'] = 2
            with self.assertRaisesRegex(ValueError, 'motion_y'):
                validate(bad, case)
            bad = deepcopy(record)
            bad['native']['flow.bin'] = 'wrong'
            with self.assertRaisesRegex(ValueError, 'center drift'):
                validate(bad, case)
            args.engine['sources']['off']['in.rgba'] = 'wrong'
            dest = parent / 'bad'
            dest.mkdir()
            with self.assertRaisesRegex(ValueError, 'changed Cycles stream'):
                restore(args, case.clip('off'), dest, False)


if __name__ == '__main__':
    if '--engine' in sys.argv:
        sys.argv.remove('--engine')
        ENGINE = True
    unittest.main()
