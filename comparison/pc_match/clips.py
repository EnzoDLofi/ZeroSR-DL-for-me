"""Matched replay I/O and provider verification. Host-only; no game hooks."""
import json
import math
import os
import re
import subprocess
from dataclasses import dataclass

import numpy as np
from build import digest
from compat import ASSET, COMMIT

RGSS = ((-.125, -.375), (.375, -.125), (-.375, .125), (.125, .375))


def require(valid, message):
    if not valid:
        raise ValueError(message)


def radical(index, base):
    scale, value = 1.0, 0.0
    while index:
        scale /= base
        index, digit = divmod(index, base)
        value += digit * scale
    return value


@dataclass(frozen=True)
class Clip:
    iw: int
    ih: int
    ow: int
    oh: int
    frames: int
    fps: float
    pattern: str
    resets: tuple = (0,)
    first: int = 0

    def __post_init__(self):
        require(64 <= self.iw <= self.ow <= 4096 and 64 <= self.ih <= self.oh <= 4096,
                'invalid dimensions')
        require(1 <= self.frames <= 4096 and 1 <= self.fps <= 240, 'invalid timeline')
        require(self.resets and self.resets[0] == 0 and
                all(0 <= f < self.frames for f in self.resets), 'invalid reset')
        require(self.pattern in ('rgss', 'halton', 'off'), 'unknown jitter pattern')

    def offset(self, frame):
        index = self.first + frame
        if self.pattern == 'rgss':
            return RGSS[index % len(RGSS)]
        if self.pattern == 'off':
            return 0., 0.
        count = math.ceil(8 * (self.ow / self.iw) ** 2)
        n = index % count + 1
        return radical(n, 2) - .5, radical(n, 3) - .5

    def write(self, folder):
        with (folder / 'source.txt').open('x') as src, (folder / 'ledger.txt').open('x') as labels:
            print('ZERO_PC_1', self.iw, self.ih, self.ow, self.oh, self.frames, self.fps, file=src)
            for f in range(self.frames):
                x, y = self.offset(f)
                print(f, f'{x:.9g}', f'{y:.9g}', int(f in self.resets), file=src)
                print(f, (f + self.first) % 4, f'{x:.9g}', f'{y:.9g}', file=labels)

    def inspect(self, folder):
        """Check the input bundle once, before handing it to independent processes."""
        n = self.iw * self.ih * self.frames
        names = ['in.rgba', 'depth.r32f', 'motion.rg16f']
        for name in names:
            require((folder / name).stat().st_size == n * 4, 'incorrect size of ' + name)
        if (folder / 'reactive.r8').exists():
            require((folder / 'reactive.r8').stat().st_size == n, 'incorrect size of reactive mask')
            names.append('reactive.r8')
        for name, dtype in (('depth.r32f', '<f4'), ('motion.rg16f', '<f2')):
            stream = np.memmap(folder / name, dtype, mode='r')
            for block in np.array_split(stream, self.frames):
                require(np.isfinite(block).all(), 'nonfinite ' + name)
                if name == 'depth.r32f':
                    require(0 <= block.min() <= block.max() <= 1, 'depth out of range')
        return {name: digest(folder / name) for name in (*names, 'source.txt', 'ledger.txt')}


def run_process(folder, args):
    folder.mkdir(mode=0o700)
    # No capture paths, model overrides or sidecar assets from a game environment.
    env = {k: v for k, v in os.environ.items() if not k.startswith(('FSR4_', 'MLSR-', 'NVSDK_NGX_'))}
    with (folder / 'stdout.txt').open('x') as out, (folder / 'stderr.txt').open('x') as err:
        rc = subprocess.run(args, check=False, cwd=folder, env=env, stdout=out, stderr=err).returncode
    if rc:
        raise RuntimeError(f'{args[0]} failed ({rc}), see {folder}/stderr.txt')
    return (folder / 'stdout.txt').read_text().splitlines()


def check_validation(lines, folder):
    # A successful queue submission and process exit do not rule out a
    # synchronization hazard. The validation layer can log to either stream.
    err = folder / 'stderr.txt'
    logs = '\n'.join(lines) + ('\n' + err.read_text(errors='replace') if err.exists() else '')
    require(not re.search(r'Validation Error:|SYNC-HAZARD-|VUID-', logs),
            f'Vulkan validation failed, see {folder}')


def parse_fsr(log):
    """Provider logs only a subset of dispatches. Verify all traced passes."""
    require("selected_id=0xf5a5ca1f01001001 selected='4.1.1 Vulkan INT8'" in log and
            '[shader-source] source=original version=4.1.1 model=int8' in log and
            'model=int8 profile=exact' in log and 'provider_rcas=disabled' in log and
            '/prepass/srgb/' in log and '/postpass/srgb/' in log, 'incomplete INT8 provenance')
    passes = re.findall(r"'pass(\d+)' role=model-calculation", log)
    traced = len(re.findall(r"'postpass' role=postpass", log))
    require(traced and passes == [str(i) for i in range(1, 13)] * traced,
            'missing or unexpected FSR model passes')
    return {'traced': traced, 'passes_per_trace': 12, 'profile': 'exact', 'transfer': 'sRGB'}


def verify_image(path, clip):
    require(path.stat().st_size == clip.frames * clip.oh * clip.ow * 4, 'short or extra output')
    pixels = np.memmap(path, np.uint8, mode='r', shape=(clip.frames, clip.oh, clip.ow, 4))
    for i, img in enumerate(pixels):
        require(np.ptp(img[::8, ::8, :3]) > 0, f'blank output frame {i}')
    return digest(path)


def library_info(provider, library):
    sha = digest(library)
    if provider == 'dlss':
        return {'binary_sha256': sha, 'binary': library.resolve().name}
    require(provider == 'fsr4', 'unknown provider')
    data = json.loads(library.with_suffix('.json').read_text())
    require(data.get('adapter_commit') == COMMIT and data.get('amd_sdk_sha256') == ASSET and
            data.get('binary_sha256') == sha and data.get('complete') and
            data.get('payloads_verified') == 618 and data.get('spirv_payloads') == 614 and
            data.get('windows_payloads') == 0, 'unverified compatibility library')
    return data


def run_vendor(bin_dir, provider, library, clip, source, out, signals='all', *, execute=run_process):
    if provider == 'fsr4':
        require(clip.ow % 8 == clip.oh % 8 == 0, 'fsr4-vk requires 8-aligned output dimensions')
    info = {'library': library_info(provider, library)}
    lines = execute(out, [(bin_dir / provider).resolve(), source.resolve(),
                          'out.rgba', library.resolve(), signals])
    check_validation(lines, out)
    if (source / 'source.txt').read_text().startswith('ZERO_PC_2 '):
        require(lines.count('camera reversed-finite per-frame') == 1, 'worker did not use measured camera')
        info['camera'] = 'reversed-finite per-frame'
    frames = [s.split()[1:] for s in lines if s.startswith('frame ')]
    require(len(frames) == clip.frames, 'wrong vendor trace length')
    for f, (index, us, reset) in enumerate(frames):
        require(int(index) == f and int(reset) == int(f in clip.resets) and
                math.isfinite(float(us)) and float(us) > 0, 'bad vendor timeline')
    for key in ('provider', 'gpu', 'signals'):
        rows = [s[len(key) + 1:] for s in lines if s.startswith(key + ' ')]
        require(len(rows) == 1, 'ambiguous ' + key)
        info[key] = rows[0]
    expected = 'fsr4-vk 4.1.1 Vulkan INT8 17700776144959180801'
    if provider == 'dlss':
        expected = 'dlss-native ' + library.resolve().name
        info['settings'] = [s[9:] for s in lines if s.startswith('settings ')]
        require(len(info['settings']) == 1, 'missing NGX settings')
    else:
        info['model'] = parse_fsr((out / 'fsr4.log').read_text())
    require(info['provider'] == expected and info['signals'].split()[0] == signals,
            'provider substitution')
    info['gpu_us'] = [float(x[1]) for x in frames]
    info['rgba_sha256'] = verify_image(out / 'out.rgba', clip)
    return info


def load_build(folder):
    data = json.loads((folder / 'build.json').read_text())
    require(data['schema'] == 1, 'incorrect build version')
    for exe, checksum in data['bin_sha256'].items():
        require(digest(folder / exe) == checksum, 'wrong binary ' + exe)
    return data

def run_zero(bin_dir, clip, source, out, temporal, sharp=0., grid='any', recenter=False,
             *, execute=run_process):
    require(clip.pattern in ('off', 'rgss') and (not temporal or clip.pattern == 'rgss'),
            'the compositor ledger has no matching sequence')
    require(grid in ('any', 'lite', 'full') and 0 <= sharp <= 1, 'invalid Zero settings')
    if recenter:
        require(temporal and 'recenter' in load_build(bin_dir).get('zero_options', []),
                'recenter requested for an unsupported Zero build')
    # Only these two files reach the compositor. Neither truth nor engine
    # buffers are command arguments or written to its private working directory.
    lines = execute(out, [(bin_dir / 'zero').resolve(), (source / 'in.rgba').resolve(),
                          (source / 'ledger.txt').resolve(), 'out.rgba',
                          f'size={clip.iw}x{clip.ih}', f'out={clip.ow}x{clip.oh}',
                          f'temporal={int(temporal)}', f'grid={grid}', f'sharp={sharp}',
                          f'ms={round(1000 / clip.fps)}', *(['recenter=1'] if recenter else [])])
    check_validation(lines, out)
    rows = [s.split() for s in lines]
    require(len(rows) == clip.frames, 'wrong compositor trace length')
    for f, row in enumerate(rows):
        require(len(row) in (5, 8) and int(row[0]) == f and int(row[1]) == (f + clip.first) % 4 and
                0 <= int(row[3]) <= f + 1 and math.isfinite(float(row[4])) and float(row[4]) > 0,
                'bad compositor timeline')
    return {
        'provider': 'ZeroSR chain_replay', 'grid': grid, 'sharp': sharp, 'temporal': temporal,
        'recenter_option': recenter,
        'verdict': [int(x[2]) for x in rows], 'locked_total': [int(x[3]) for x in rows],
        'voted': sum(len(x) == 8 for x in rows), 'gpu_us': [float(x[4]) for x in rows],
        'rgba_sha256': verify_image(out / 'out.rgba', clip),
    }
