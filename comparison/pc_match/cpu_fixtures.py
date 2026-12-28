"""Build and test the non-vendor PC fixtures on Mesa software GL in a fresh directory."""

from argparse import ArgumentParser
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent


def software_env(vendor, cache):
    path = vendor.resolve(strict=True)
    if json.loads(path.read_text())['ICD']['library_path'].split('/')[-1] != 'libEGL_mesa.so.0':
        raise ValueError('expected the Mesa EGL manifest')
    return dict(os.environ, __EGL_VENDOR_LIBRARY_FILENAMES=str(path), EGL_PLATFORM='surfaceless',
                LIBGL_ALWAYS_SOFTWARE='1', GALLIUM_DRIVER='llvmpipe', MESA_LOADER_DRIVER_OVERRIDE='swrast',
                MESA_SHADER_CACHE_DIR=str(cache), LP_NUM_THREADS='1', OMP_NUM_THREADS='1',
                OPENBLAS_NUM_THREADS='1', MKL_NUM_THREADS='1')


def check_log(name, output):
    renderers = re.findall(r'Station GL ([^,\n]+)', output)
    if name in ('station', 'oracle') and not renderers:
        raise ValueError('missing GL renderer for ' + name)
    if any(not item.startswith('llvmpipe (') for item in renderers):
        raise ValueError('unexpected renderer in ' + name)
    if not re.search(r'^Ran [1-9]\d* tests? in ', output, re.MULTILINE) or not output.rstrip().endswith('\nOK'):
        raise ValueError('missing or skipped tests in ' + name)


def main():
    p = ArgumentParser(description=__doc__)
    p.add_argument('--mesa', type=Path, default=Path('/usr/share/glvnd/egl_vendor.d/50_mesa.json'))
    p.add_argument('--engine', action='store_true', help='also render both Blender CPU fixtures')
    args = p.parse_args()
    if int(os.getenv('THOR_JOBS', '0')) < 1:
        p.error('run through scripts/host_slots.py')
    with tempfile.TemporaryDirectory() as work:
        dest = Path(work) / 'bin'
        env = software_env(args.mesa, Path(work) / 'cache')
        command = [sys.executable, '-B']
        subprocess.run([*command, HERE / 'build.py', dest, '--oracle', '--phase', '--transitions'],
                       env=env, check=True)
        tests = [(name, dest) for name in ('measure', 'phase', 'motion_bins', 'station', 'oracle')]
        if args.engine:
            tests.extend([('cycles', '--engine'), ('scale_cycles', '--engine')])
        for name, arg in tests:
            print('Checking', name, flush=True)
            result = subprocess.run([*command, HERE / ('test_' + name + '.py'), arg], env=env,
                                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
            print(result.stdout, end='', flush=True)
            result.check_returncode()
            check_log(name, result.stdout)


if __name__ == '__main__':
    main()
