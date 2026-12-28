"""Keep hidden hardware selection and silently skipped compiled tests out of software checks."""

from pathlib import Path
import tempfile
import unittest

from cpu_fixtures import check_log, software_env


class CpuFixtures(unittest.TestCase):
    def test_manifest(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'vendor.json'
            path.write_text('{"ICD":{"library_path":"libEGL_nvidia.so.0"}}')
            with self.assertRaises(ValueError):
                software_env(path, Path(directory))
            path.write_text('{"ICD":{"library_path":"/usr/lib/libEGL_mesa.so.0"}}')
            env = software_env(path, Path(directory))
            self.assertEqual(env['__EGL_VENDOR_LIBRARY_FILENAMES'], str(path.resolve()))
            self.assertEqual(env['LIBGL_ALWAYS_SOFTWARE'], '1')
            self.assertEqual(env['GALLIUM_DRIVER'], 'llvmpipe')

    def test_renderer(self):
        ok = 'Ran 5 tests in 1.9s\n\nOK\n'
        mesa = '.Station GL llvmpipe (LLVM 23.1.7, 256 bits), 4.6\n'
        check_log('measure', ok)
        check_log('station', mesa + ok)
        for name, log in [('station', ok), ('oracle', mesa + 'Station GL actual hardware, 4.5\n' + ok),
                          ('phase', ok.replace('OK', 'OK (skipped=1)')),
                          ('station', mesa + 'OK\n'), ('measure', ok.replace('5 tests', '0 tests'))]:
            with self.subTest(name=name, log=log), self.assertRaises(ValueError):
                check_log(name, log)


if __name__ == '__main__':
    unittest.main()
