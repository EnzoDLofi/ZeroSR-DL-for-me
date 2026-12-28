"""Validate a retired private capture and generate matched, reset-at-start streams."""
import argparse
import json
import math
import re
import sys
from pathlib import Path

import numpy as np
from instrument import HERE, digest, require
from isolated import BUILDER, DIAGNOSTIC, PIN, RUNTIME

sys.path.insert(0, str(HERE.parent))
from clips import RGSS, Clip, radical

FORMAT = {97: 8, 122: 4}
PATTERN = {1: 'rgss', 2: 'off', 3: 'native'}


def mode(path):
    line = path.read_text().split()
    require(len(line) == 4 and line[0] == 'ZERO_LS_1', 'wrong marker')
    key, n, skip = map(int, line[1:])
    require(key in PATTERN and 1 <= n <= 32 and 0 <= skip <= 1000000, 'bad interval')
    return PATTERN[key], n, skip


def metadata(path):
    with path.open('rb') as f:
        line = f.readline(1024)
    fields = line.decode().split()
    require(line.endswith(b'\n') and len(fields) == 36 and fields[0] == 'ZERO_LS_1', 'bad header')
    index, serial, picture, w, h, ow, oh, pw, ph, fmt = map(int, fields[1:11])
    x, y = map(float, fields[11:13])
    phases, reset, motion, actors = map(int, fields[13:17])
    near, far, fov, *matrix = map(float, fields[17:])
    require(64 <= w < ow <= 4096 and 64 <= h < oh <= 4096 and
            w <= pw <= 4096 and h <= ph <= 4096 and fmt in FORMAT, 'invalid active extent')
    require(0 <= index <= 31 and picture > 0 and serial >= 0 and reset in (0, 1) and
            motion in (0, 1) and actors >= 0 and 1 <= phases <= 64, 'bad counters')
    require(abs(x) <= .5 and abs(y) <= .5, 'bad phase')
    require(all(math.isfinite(v) for v in matrix) and matrix[12:] == [0, 0, -1, 0]
            and matrix[0] > 0 and matrix[5] > 0 and matrix[10] < -1 and matrix[11] < 0,
            'expected a finite non-inverted perspective camera')
    # This engine uses row-major clip z in [-w, w], stored as (ndc_z + 1) / 2.
    # Check both planes via reconstruction to avoid unstable cancellation at a distant far plane.
    require(0 < near < far < 1e9 and 0 < fov < math.pi and
            math.isclose(fov, 2 * math.atan(1 / matrix[5]), rel_tol=1e-5) and
            math.isclose(matrix[10], -(far + near) / (far - near), rel_tol=2e-6) and
            math.isclose(matrix[11], -2 * near * far / (far - near), rel_tol=2e-6), 'camera disagreement')
    expected = len(line) + (FORMAT[fmt] + 8) * w * h + FORMAT[fmt] * ow * oh
    require(path.stat().st_size == expected, 'truncated or oversized packet')
    return {'index': index, 'serial': serial, 'picture': picture, 'w': w, 'h': h, 'ow': ow, 'oh': oh,
            'padded': [pw, ph], 'fmt': fmt, 'x': x, 'y': y, 'host_phases': phases, 'reset': reset,
            'motion': motion, 'actors': actors, 'near': near, 'far': far, 'fov': fov,
            'projection': matrix, 'sha256': digest(path)}


def inspect(folder):
    require(not folder.is_symlink() and all(p.is_file() and not p.is_symlink() for p in folder.iterdir()),
            'unsafe capture folder')
    pattern, n, skip = mode(folder / 'capture.start')
    require(mode(folder / 'capture.done') == (pattern, n, skip), 'incomplete capture')
    names = [f'{i:03}.frame' for i in range(n)]
    require({p.name for p in folder.iterdir()} == {'capture.start', 'capture.done', *names},
            'missing or extra packets')
    rows = [metadata(folder / name) for name in names]
    first = rows[0]
    require(first['serial'] >= skip, 'early capture')
    for i, row in enumerate(rows):
        require(row['picture'] == first['picture'] + i and row['serial'] == first['serial'] + i and
                row['index'] == i and (not i or row['motion'] and not row['reset']), 'discontinuity')
        require(all(row[k] == first[k] for k in
                    ('w', 'h', 'ow', 'oh', 'padded', 'fmt', 'host_phases')), 'format or size changed')
        if pattern == 'native':
            continue
        xy = RGSS[i % 4] if pattern == 'rgss' else (0, 0)
        require(math.dist(xy, (row['x'], row['y'])) <= .00028, 'measured phase mismatch')
    if pattern == 'native':
        n = first['host_phases']
        def matches(first_phase):
            for i, row in enumerate(rows):
                k = (first_phase + i) % n + 1
                if math.dist((.5 - radical(k, 2), radical(k, 3) - .5), (row['x'], row['y'])) > .00028:
                    return False
            return True
        require(any(matches(j) for j in range(n)), 'native camera sequence not observed')
    return pattern, rows


def color(buf, fmt, n):
    if fmt == 97:
        a = np.frombuffer(buf, '<f2', n * 4).reshape(n, 4)[:, :3].astype(np.float32)
    else:
        packed = np.frombuffer(buf, '<u4', n)
        a = np.empty((n, 3), np.float32)
        # Positive float channels have the same exponent and bias as binary16.
        for i, shift, mask, extra in ((0, 0, 2047, 4), (1, 11, 2047, 4), (2, 22, 1023, 5)):
            bits = ((packed >> shift) & mask).astype('<u2') << extra
            a[:, i] = bits.view('<f2')
    require(np.isfinite(a).all(), 'nonfinite color')
    clipped = int(np.count_nonzero((a > 1) | (a < 0)))
    linear = np.square(np.clip(a, 0., 1.))
    srgb = np.where(linear <= .0031308, 12.92 * linear, 1.055 * linear ** (1 / 2.4) - .055)
    pixels = np.full((n, 4), 255, np.uint8)
    pixels[:, :3] = np.rint(srgb * 255)
    return pixels, clipped


def unpack(path, info):
    with path.open('rb') as f:
        f.readline(1024)
        n, m = info['w'] * info['h'], info['ow'] * info['oh']
        fmt = info['fmt']
        source, a = color(f.read(n * FORMAT[fmt]), fmt, n)
        depth = np.frombuffer(f.read(n * 4), '<f4')
        mv = np.frombuffer(f.read(n * 4), '<f2').reshape(n, 2)
        display, b = color(f.read(m * FORMAT[fmt]), fmt, m)
        require(not f.read(1) and digest(path) == info['sha256'], 'changed packet')
    require(np.isfinite(mv).all() and 0 <= depth.min() <= depth.max() <= 1, 'invalid motion or depth')
    info.update(clipped_input_channels=a, clipped_output_channels=b,
                depth_range=[float(depth.min()), float(depth.max())],
                nonzero_motion_ppm=round(1e6 * np.mean(np.any(mv != 0, axis=1))))
    return source, np.float32(1.) - depth, mv, display


def verify_run(run):
    outer = json.loads((run / 'outer.json').read_text())
    inner = json.loads((run / 'cache/isolated.json').read_text())
    require(outer['mode'] == inner['mode'] == 'take' and outer['code'] == inner['code'] == 0 and
            outer['net_namespace'] != inner['network'] and outer['builder'] == BUILDER and
            outer['diagnostic'] == DIAGNOSTIC and outer['runtime'] == PIN[RUNTIME] and
            outer['source_unchanged'] and inner['reason'] == 'captured' and
            all(inner[k] for k in ('loopback_only', 'content_read_only', 'no_sessions',
                                    'graceful', 'active_runtime')), 'unverified run')
    return outer, inner


def provider_receipt(path, n):
    require(path.stat().st_size < 64 << 20 and not path.is_symlink(), 'invalid operator log')
    log = path.read_text(errors='replace')
    required = ('sandbox: confining the game (HOS_SANDBOX=strict)',
                'sandbox: files and folders confined by the builder (Landlock ABI ',
                'sandbox: the network closed (seccomp, every thread)',
                'feature dlss snippet: /game/ngx/libnvidia-ngx-dlss.so version: 310.9.16',
                'vk: NVIDIA DLSS: NGX started', 'ZERO_LS armed ', f'ZERO_LS complete {n} frames')
    require(all(marker in log for marker in required) and 'ZERO_LS incomplete' not in log,
            'missing sandbox or provider evidence')
    presets = set(re.findall(r'Info: \(Quality\).*?using title default Preset (\w+)', log))
    require(len(presets) == 1, 'ambiguous Quality preset')
    return {'sha256': digest(path), 'strict': True, 'landlock': True, 'seccomp': True,
            'secure_load': '310.9.16', 'quality_default': presets.pop()}


def pack(run, output, fps):
    outer, inner = verify_run(run)
    folder = run / 'cache/capture'
    pattern, rows = inspect(folder)
    proof = provider_receipt(run / 'cache/provider.log', len(rows))
    require(mode(folder / 'capture.start') == (outer['pattern'], outer['frames'], outer['skip']),
            'wrong requested interval')
    a = rows[0]
    # Use the measured labels throughout. The offline arms begin with no history,
    # including when the live provider had already accumulated prior frames.
    clip = Clip(a['w'], a['h'], a['ow'], a['oh'], len(rows), fps,
                'halton' if pattern == 'native' else pattern)
    output.mkdir(mode=0o700)
    with ((output / 'source.txt').open('x') as camera, (output / 'current.txt').open('x') as current,
          (output / 'ledger.txt').open('x') as ledger, (output / 'in.rgba').open('xb') as color_stream,
          (output / 'depth.r32f').open('xb') as depth_stream,
          (output / 'motion.rg16f').open('xb') as motion_stream,
          (output / 'active.rgba').open('xb') as active):
        for stream, code in ((camera, 2), (current, 1)):
            print(f'ZERO_PC_{code}', clip.iw, clip.ih, clip.ow, clip.oh, clip.frames, clip.fps, file=stream)
        for i, row in enumerate(rows):
            source, depth, motion, display = unpack(folder / f'{i:03}.frame', row)
            for array, dest in ((source, color_stream), (depth, depth_stream), (motion, motion_stream),
                                (display, active)):
                array.tofile(dest)
            x, y = row['x'], row['y']
            print(i, x, y, int(i == 0), row['near'], row['far'], row['fov'], file=camera)
            print(i, x, y, int(i == 0), file=current)
            if pattern != 'native':
                print(i, i % 4, x, y, file=ledger)
    digests = clip.inspect(output)
    for name in ('active.rgba', 'current.txt'):
        digests[name] = digest(output / name)
    report = {'schema': 1, 'measured': rows, 'requested': pattern, 'nominal_fps': fps,
              'input': digests, 'live_history': not a['reset'], 'original_unchanged': True,
              'gpu': inner['gpu'], 'runtime': outer['runtime'], 'verified_files': outer['verified_files'],
              'diagnostic': outer['diagnostic'], 'provider_log': proof, 'source_space': 'sqrt LDR',
              'outer_sha256': digest(run / 'outer.json'), 'inner_sha256': digest(run / 'cache/isolated.json'),
              'armed': {'skip': outer['skip'], 'new_game': outer['new_game'], 'skip_story': outer['skip_story']},
              'replay_space': 'sRGB 8-bit', 'camera': 'reversed finite', 'truth': None}
    with (output / 'take.json').open('x') as f:
        json.dump(report, f, indent=2, allow_nan=False)
    print(f'{pattern} {clip.iw}x{clip.ih} -> {clip.ow}x{clip.oh}, {clip.frames} frames')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('run', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--fps', type=float, default=60, help='nominal replay rate')
    opts = parser.parse_args()
    pack(opts.run, opts.output, opts.fps)
