#!/usr/bin/env python3
"""Build and verify the pinned independent INT8 Vulkan provider in a private clone."""
from argparse import ArgumentParser
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

from build import digest

COMMIT = 'b0125ea9798633750f83ebabbc00279bcb49d8dd'
ASSET = 'd0dcccc74a43c44ba435b7a369b456e0970d8a4464e4bd683119b374f2c9fb46'


def verify(root, runtime, manifest):
    """Bind the selected native catalog and source identity to this Linux ELF."""
    generated = runtime.parent / 'generated'
    packs = sorted((generated / 'embedding').glob('*/assets/manifest.json'))
    if len(packs) != 1:
        raise ValueError('expected a single embedding pack, use a clean build')
    subprocess.run([sys.executable, '-B', root / 'tools/validate/elf-assets.py', runtime,
                    packs[0].parent, manifest, '--storage-index', generated / 'embedded-storage.json'],
                   check=True, cwd=root)
    data = json.loads(manifest.read_text())
    if (not data['complete'] or data['payloads_verified'] != 618 or data['spirv_payloads'] != 614
            or data['windows_payloads'] or data['binary_sha256'] != digest(runtime)):
        raise ValueError('unexpected payload selection')
    data.update(adapter_commit=COMMIT, amd_sdk_sha256=ASSET, native_catalog_sha256=digest(packs[0]))
    data['binary'] = runtime.name
    manifest.write_text(json.dumps(data, indent=2, sort_keys=True) + '\n')


def build(args):
    root = args.clone.resolve()
    dll = args.amd.resolve()
    jobs = str(max(1, int(os.getenv('THOR_JOBS', '1'))))
    runtime = root / 'build/linux/amd_fidelityfx_upscaler_vk.so'
    if digest(dll) != ASSET:
        raise ValueError('requires the pinned AMD 4.1.1 SDK DLL')

    def git(*params):
        return subprocess.check_output(['git', *params], cwd=root, text=True)

    if (git('rev-parse', 'HEAD').strip() != COMMIT or git('status', '--short', '-uno')
            or not git('submodule', 'status').strip()
            or any(not s.startswith(' ') for s in git('submodule', 'status', '--recursive').splitlines())):
        raise ValueError('use a private clean pinned clone with recursive submodules')
    if not args.verify_only:
        # setup.py supplies --parallel 4 in two internal CMake invocations. Limit
        # them to this host reservation without touching the upstream checkout.
        with tempfile.TemporaryDirectory(dir=root) as td:
            shim = Path(td) / 'cmake'
            shim.write_text("""#!/usr/bin/env python3
import os, sys
args = sys.argv[1:]
if '--parallel' in args:
    args[args.index('--parallel') + 1] = os.environ['THOR_JOBS']
cmake = os.environ['MATCH_CMAKE']
os.execv(cmake, [cmake, *args])
""")
            shim.chmod(0o700)
            env = dict(os.environ, MATCH_CMAKE=shutil.which('cmake'), PATH=td + ':' + os.environ['PATH'],
                       THOR_JOBS=jobs, CMAKE_BUILD_PARALLEL_LEVEL=jobs, FSR4_BUILD_JOBS=jobs,
                       TMPDIR=td, PYTHONDONTWRITEBYTECODE='1')
            subprocess.run([sys.executable, '-B', 'tools/setup.py', '--dll', dll],
                           cwd=root, env=env, check=True)
            subprocess.run(['bash', 'tools/build/linux.sh'], cwd=root, env=env, check=True)
    verify(root, runtime, runtime.with_suffix('.json'))


if __name__ == '__main__':
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('clone', type=Path, help='pinned local fsr4-vk checkout with submodules')
    parser.add_argument('amd', type=Path, help='local AMD FidelityFX SDK 4.1.1 DLL')
    parser.add_argument('--verify-only', action='store_true')
    build(parser.parse_args())
