"""Exercise both staging formats, sign conventions and failed takes on lavapipe."""
import argparse
import subprocess
import tempfile
from pathlib import Path

import numpy as np
from instrument import HERE, require
from pack import inspect, unpack

PHASE = ((-.125, -.375), (.375, -.125), (-.375, .125), (.125, .375))


def compare(path, i, case, pattern):
    with path.open('rb') as f:
        meta = f.readline().decode().split()
        pixels = f.read()
    require(meta[:10] == ['ZERO_LS_1', str(i), str(i + 1), str(101 + i), '80', '64',
                          '120', '96', '96', '72'], 'frame or crop')
    if pattern != 'native':
        require(tuple(map(float, meta[11:13])) == (PHASE[i] if pattern == 'rgss' else (0, 0)),
                'camera sign or phase')
    require(meta[13:17] == ['18', str(int(i == 0)), str(int(i > 0)), '7'], 'motion')
    red = (i + 1) * .125

    def color(r, g):
        a = np.asarray([r, g, .125, 1], dtype='<f2')
        if case != 'packed':
            require(meta[10] == '97', 'RGBA16F')
            return a.tobytes()
        require(meta[10] == '122', 'B10G11R11')
        x, y, z, _ = map(int, a.view('<u2'))
        return ((x >> 4) | ((y >> 4) << 11) | ((z >> 5) << 22)).to_bytes(4, 'little')

    depth = np.asarray(.25, dtype='<f4').tobytes()
    motion = np.asarray([1, -2], dtype='<f2').tobytes()
    require(pixels == color(red, .75) * 5120 + depth * 5120 + motion * 5120 +
            color(.875, red) * 11520, 'pre/post image bytes or padding')


def check_workers(tmp, root):
    # All malformed labels must fail before any provider is created. The
    # unwritable test double for a runtime is the worker binary itself.
    fixture = tmp / 'camera'
    fixture.mkdir()
    for label in ('0 0 0 1 .1 .1 1', '0 0 0 1 0 100 2', '0 0 0 1 .2 500 4',
                  '0 0 0 1 .2 500', '0 0 0 1 .1 500 inf'):
        (fixture / 'source.txt').write_text('ZERO_PC_2 768 432 1152 648 1 60\n' + label + '\n')
        for name in ('dlss', 'fsr4'):
            binary = (root / name).resolve()
            cp = subprocess.run([binary, fixture, 'unused', binary], cwd=fixture, capture_output=True,
                                env={'PATH': '/usr/bin', 'HOME': str(tmp), 'VK_DRIVER_FILES': '/no-gpu'},
                                check=False)
            require(cp.returncode != 0 and b'invalid camera' in cp.stderr and not cp.stdout,
                    'malformed camera reached a worker')
    print('PASS measured camera parser rejection')


def test(tmp, icd, source=None):
    exe = tmp / 'smoke'
    optional = ['-DZERO_LS_MATH', '-I', source / 'gpu/vk'] if source else []
    env = {'PATH': '/usr/bin', 'HOME': str(tmp), 'TMPDIR': str(tmp), 'XDG_RUNTIME_DIR': str(tmp),
           'XDG_CACHE_HOME': str(tmp), 'VK_DRIVER_FILES': str(icd.resolve()), 'LP_NUM_THREADS': '1',
           'ZERO_LS_SKIP': '1', 'ZERO_LS_FRAMES': '4'}
    subprocess.run(['g++', '-std=c++20', '-Wall', '-Wextra', '-Werror', '-O1',
                    '-Wno-missing-field-initializers', *optional, HERE / 'smoke.cpp', '-lvulkan',
                    '-o', exe], env=env, check=True)
    for case in ('f16', 'packed', 'center', 'native', 'wrong', 'gap', 'reset', 'late', 'failed', 'hdr',
                 'bad-mode', 'stale', 'symlink', 'unbounded'):
        pattern = {'center': 'off', 'native': 'native'}.get(case, 'rgss')
        folder = tmp / case
        folder.mkdir(mode=0o700)
        active = folder
        if case == 'bad-mode':
            folder.chmod(0o755)
        if case == 'stale':
            (folder / '000.frame').write_bytes(b'original')
        if case == 'symlink':
            active = tmp / 'link'
            active.symlink_to(folder)
        refused = case in ('bad-mode', 'stale', 'symlink', 'unbounded')
        child = dict(env, ZERO_LS_PATTERN=pattern, ZERO_LS_CAPTURE=str(active))
        if case == 'unbounded':
            child['ZERO_LS_FRAMES'] = '1000'
        subprocess.run([exe, 'refused' if refused else case], check=True, cwd=tmp, env=child)
        complete = case in ('f16', 'packed', 'center', 'native')
        require((folder / 'capture.done').exists() == complete, 'commit rule ' + case)
        if refused:
            require(not (folder / 'capture.start').exists(), 'unwanted file')
        if case == 'stale':
            require((folder / '000.frame').read_bytes() == b'original', 'clobbered file')
        if complete:
            if case != 'native' or source:
                label, rows = inspect(folder)
                require(label == pattern and len(rows) == 4, 'unpack timeline')
                for row in rows:
                    rgb, depth, motion, out = unpack(folder / f"{row['index']:03}.frame", row)
                    require(np.all(depth == .75) and np.all(motion == (1, -2)), 'unpack depth or motion')
                    require(np.all(rgb[:, 1:] == (198, 34, 255)) and
                            np.all(out[:, 0] == 227), 'color conversion')
            require((folder / 'capture.start').read_bytes() ==
                    (folder / 'capture.done').read_bytes(), 'completion protocol')
            for i in range(4):
                compare(folder / f'{i:03}.frame', i, case, pattern)
    print('PASS 14 private synthetic Vulkan cases' + (' with host projection math' if source else ''))


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('icd', type=Path, help='lavapipe ICD')
    p.add_argument('--source', type=Path, help='also test the pinned host camera equations')
    p.add_argument('--workers', type=Path, help='exercise measured camera validation on built workers')
    args = p.parse_args()
    with tempfile.TemporaryDirectory() as temp:
        test(Path(temp), args.icd, args.source)
        if args.workers:
            check_workers(Path(temp), args.workers)
