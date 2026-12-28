"""Cheap file/protocol checks. GPU behavior is tested by probe.py."""
import os
from pathlib import Path
import tempfile
import unittest

from clips import Clip, RGSS, check_validation, parse_fsr, run_vendor, run_zero, verify_image
from validation import classify


class MatchTests(unittest.TestCase):
    def test_validation_requires_device_layer_and_reports_internal_hazards(self):
        trace = 'frame 0 1742.7 1\n'
        layer = 'VK_LAYER_KHRONOS_validation\nlibVkLayer_khronos_validation.so'
        with self.assertRaisesRegex(ValueError, 'layer absent'):
            classify(trace, layer, 1)
        log = 'vkCreateDevice layer callstack\n' + layer
        self.assertTrue(classify(trace, log, 1)['clean'])
        with self.assertRaisesRegex(ValueError, 'incomplete'):
            classify(trace, log, 2)
        err = ('Validation Error: [ SYNC-HAZARD-WRITE-AFTER-WRITE ]\n'
               'vkCmdClearColorImage(): WRITE_AFTER_WRITE hazard detected. '
               'Transition by vkCmdPipelineBarrier[nv.ngx.dlss.Evaluate].\n')
        data = classify(trace + err, log, 1)
        self.assertFalse(data['clean'])
        self.assertEqual(data['clear_after_ngx_barrier'], 1)
        self.assertEqual(data['clear_after_unlabelled_barrier'], 0)
        data = classify(trace, log + '\n' + err.replace('[nv.ngx.dlss.Evaluate]', ''), 1)
        self.assertEqual(data['clear_after_unlabelled_barrier'], 1)

    def test_validation_is_independent_of_process_status(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            check_validation(['frame 0 1700 1'], root)
            for marker in ('SYNC-HAZARD-WRITE-AFTER-WRITE', 'Validation Error: [', 'VUID-vkCmd'):
                with self.assertRaisesRegex(ValueError, 'validation failed'):
                    check_validation([marker], root)
                (root / 'stderr.txt').write_text(marker)
                with self.assertRaisesRegex(ValueError, 'validation failed'):
                    check_validation(['frame 0 1700 1'], root)
                (root / 'stderr.txt').unlink()

    def test_patterns_and_resets(self):
        with tempfile.TemporaryDirectory(dir=os.getenv('TMPDIR')) as scratch:
            root = Path(scratch)
            clip = Clip(96, 64, 144, 96, 8, 60, 'rgss', (0, 4))
            clip.write(root)
            self.assertEqual([clip.offset(i) for i in range(8)], list(RGSS) * 2)
            source = (root / 'source.txt').read_text().splitlines()
            self.assertEqual([int(x.split()[-1]) for x in source[1:]], [1, 0, 0, 0] * 2)
            self.assertEqual((root / 'ledger.txt').read_text().splitlines()[0], '0 0 -0.125 -0.375')
            with self.assertRaises(FileExistsError):
                clip.write(root)
            halton = Clip(96, 64, 144, 96, 20, 30, 'halton')
            self.assertEqual(halton.offset(0), halton.offset(18))
            self.assertNotEqual(halton.offset(0), halton.offset(4))
            with self.assertRaisesRegex(ValueError, 'no matching'):
                run_zero(root, halton, root, root, True)
            (root / 'build.json').write_text('{"schema":1,"bin_sha256":{}}')
            with self.assertRaisesRegex(ValueError, 'unsupported Zero'):
                run_zero(root, clip, root, root, True, recenter=True)

    def test_truncation_and_invalid_motion(self):
        with tempfile.TemporaryDirectory(dir=os.getenv('TMPDIR')) as scratch:
            root = Path(scratch)
            clip = Clip(64, 64, 64, 64, 1, 30, 'off')
            clip.write(root)
            for name in ['in.rgba', 'depth.r32f', 'motion.rg16f']:
                (root / name).write_bytes(bytes(64 * 64 * 4))
            self.assertEqual(len(clip.inspect(root)), 5)
            with self.assertRaisesRegex(ValueError, 'blank'):
                verify_image(root / 'in.rgba', clip)
            (root / 'motion.rg16f').write_bytes(b'\xff\xff' + bytes(64 * 64 * 4 - 2))
            with self.assertRaisesRegex(ValueError, 'nonfinite'):
                clip.inspect(root)
            (root / 'motion.rg16f').write_bytes(b'')
            with self.assertRaisesRegex(ValueError, 'incorrect size'):
                clip.inspect(root)

    def test_compatibility_grid(self):
        for dims in [(960, 540), (956, 544)]:
            with self.assertRaisesRegex(ValueError, '8-aligned output'):
                run_vendor(None, 'fsr4', None, Clip(638, 360, *dims, 1, 30, 'rgss'), None, None)
        # The guard does not restrict input size or the native DLSS path.
        for provider, dims in [('fsr4', (960, 544)), ('dlss', (960, 540))]:
            with self.assertRaises(FileNotFoundError):
                run_vendor(None, provider, Path('missing-so'), Clip(639, 359, *dims, 1, 30, 'rgss'),
                           None, None)

    def test_measured_camera_requires_matching_worker(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            runtime = root / 'libnvidia-ngx-dlss.so.stub'
            runtime.touch()
            clip = Clip(64, 64, 96, 96, 1, 60, 'off')
            (root / 'source.txt').write_text('ZERO_PC_2 64 64 96 96 1 60\n0 0 0 1 .1 100 1.2\n')
            with self.assertRaisesRegex(ValueError, 'measured camera'):
                run_vendor(root, 'dlss', runtime, clip, root, root, execute=lambda *args: [])

    def test_reject_missing_model_dispatches(self):
        with self.assertRaisesRegex(ValueError, 'provenance'):
            parse_fsr('FSR 3')
        header = ("selected_id=0xf5a5ca1f01001001 selected='4.1.1 Vulkan INT8'\n"
                  '[shader-source] source=original version=4.1.1 model=int8\n'
                  'model=int8 profile=exact\nprovider_rcas=disabled\n/prepass/srgb/\n/postpass/srgb/\n')
        passes = ''.join(f"'pass{i}' role=model-calculation\n" for i in range(1, 13))
        good = header + passes + "'postpass' role=postpass"
        self.assertEqual(parse_fsr(good)['traced'], 1)
        with self.assertRaisesRegex(ValueError, 'passes'):
            parse_fsr(good.replace('pass6', 'pass7'))


if __name__ == '__main__':
    unittest.main()
