"""Validate the bounded interleaved 4x4 grid against a direct small Cycles render."""
import json
import shutil
import sys
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

import numpy as np
from build import digest
from cycles_capture import CENTERS, SOURCES, Case, check_engine, fresh_render, validate
from scale_cycles import GRID, pack

ENGINE = False
SMALL = Case('walk', 9, (256, 144), (384, 216), 4)


def compare(parent):
    a, b = (parent / n for n in ('grid', 'direct'))
    for key in (*CENTERS, *SOURCES):
        if digest(a / key) != digest(b / key):
            raise ValueError('changed ' + key)
    errors = {}
    for key, dtype, limit in (('truth.rgba', 'u1', .01), ('truth.rgb16f', '<f2', .0001)):
        left, right = (np.fromfile(p / key, dtype).astype('f4') for p in (a, b))
        delta = abs(left - right)
        if delta.size == 0 or not np.isfinite(delta).all() or not delta.mean() < limit:
            raise ValueError('wrong interleaved colors')
        errors[key] = float(delta.mean()), float(delta.max())
    return errors


class Captures(unittest.TestCase):
    def test_dimension_guard(self):
        case = replace(SMALL, output=(1920, 1080))
        from cycles_capture import SCRIPT
        record = {'schema': 1, 'renderer_sha256': digest(SCRIPT), 'settings': case.settings()}
        with self.assertRaisesRegex(ValueError, 'bounded AA witness'):
            validate(record, case)
        record['grid'] = {'sampler': 'stale'}
        with self.assertRaisesRegex(ValueError, 'supersampling setup'):
            validate(record, case)

    def test_projection(self):
        if not ENGINE:
            self.skipTest('pass --engine to compare real Blender output')
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            for name, options in (('grid', {'program': GRID}), ('direct', {})):
                dest = folder / name
                dest.mkdir()
                data = fresh_render(Path(shutil.which('blender')), dest, SMALL, 'rgss', True,
                                    folder / (name + '.log'), **options)
                check_engine(data, SMALL.frames)
                if name == 'grid':
                    self.assertEqual(data['subpasses'], 4*SMALL.frames)
                    self.assertEqual(data['film'], [768, 432])
            compare(folder)

    def test_reuse(self):
        if not ENGINE:
            self.skipTest('pass --engine to check cross-ratio capture')
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            first, second = root / 'one', root / 'two'
            exe = Path(shutil.which('blender'))
            alt = replace(SMALL, source=(192, 108))
            pack(first, SMALL, exe)
            pack(second, alt, exe, first)
            a, b = (json.loads((folder / 'index.json').read_text()) for folder in (first, second))
            self.assertEqual(b['grid']['reused_index_sha256'], digest(first / 'index.json'))
            self.assertNotEqual(a['sources'], b['sources'])
            self.assertEqual(a['reference'], b['reference'])
            self.assertEqual(a['native'], b['native'])
            for k in a['reference']:
                self.assertTrue((first / 'reference' / (k + '.zst')).samefile(second / 'reference' / (k + '.zst')))
            b['grid']['reference_proof']['subpasses'] -= 1
            with self.assertRaisesRegex(ValueError, 'incomplete supersample grid'):
                validate(b, alt)


if __name__ == '__main__':
    if '--engine' in sys.argv:
        sys.argv.remove('--engine')
        ENGINE = True
    unittest.main()
