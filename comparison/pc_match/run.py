#!/usr/bin/env python3
"""One reproducible matched timeline. Use a fresh private destination per run."""
from argparse import ArgumentParser, ArgumentTypeError
from dataclasses import asdict
import json
import math
from pathlib import Path
import shutil
import subprocess
import tempfile

import numpy as np

from build import HERE, digest, tree
from clips import Clip, load_build, require, run_vendor, run_zero, verify_image
from measure import measure
import cycles_capture
import previous
from streams import pack
import phase

TRUTH = {'truth.rgba': 4, 'truth.rgb16f': 6, 'flow.bin': 4, 'id.bin': 1,
         'instance.u32': 4, 'coverage.r8': 1}
INPUT = {'in.rgba': 4, 'motion.rg16f': 4, 'depth.r32f': 4, 'reactive.r8': 1}


def size(value):
    try:
        w, h = map(int, value.split('x'))
        if min(w, h) >= 64 and max(w, h) <= 4096:
            return w, h
    except ValueError:
        pass
    raise ArgumentTypeError('expected WxH, each in [64, 4096]')


def parse():
    p = ArgumentParser(description=__doc__)
    p.add_argument('bin', type=Path)
    p.add_argument('output', type=Path)
    p.add_argument('--textures', type=Path, help='texture inputs for the original world scenes')
    p.add_argument('--cycles', type=Path, help='frozen Blender engine capture for turbine')
    p.add_argument('--scene', choices=('town', 'mix', 'forest', 'scrub', 'station', 'turbine'), default='forest')
    p.add_argument('--camera', choices=('rest', 'pan', 'turn', 'walk', 'strafe', 'stopgo', 'cut'), default='walk')
    p.add_argument('--hud', choices=('fixed', 'blink', 'hidden', 'shifted', 'post'), default='hidden')
    p.add_argument('--effect', choices=('base', 'bare', 'tram', 'wind', 'glass', 'sparks', 'stacked',
                                        'soft', 'taa', 'grain'), default='base', help='station only')
    p.add_argument('--seed', type=int, default=6133)
    p.add_argument('--input', type=size, default=(1280, 720))
    p.add_argument('--display', type=size, default=(1920, 1080))
    p.add_argument('--frames', type=int, default=24)
    p.add_argument('--warm', type=int, default=12)
    p.add_argument('--fps', type=float, default=30)
    p.add_argument('--spp', type=int, default=16)
    p.add_argument('--resize', type=size, help='new input size at --change, with a context reset')
    p.add_argument('--change', type=int, default=12)
    p.add_argument('--bias', default='0', help='number, native or amd')
    p.add_argument('--patterns', choices=('rgss', 'off', 'halton'), nargs='+', default=['rgss', 'off', 'halton'])
    p.add_argument('--diagnostics', action='store_true', help='ablate vendor signals on rotated grid')
    p.add_argument('--dlss', type=Path)
    p.add_argument('--fsr4', type=Path)
    p.add_argument('--recenter', action='store_true', help='request the Zero recenter=1 candidate')
    p.add_argument('--sharp', type=float, default=0.)
    p.add_argument('--grid', choices=('any', 'lite', 'full'), default='any')
    p.add_argument('--previous', type=Path, help='check identities against report.json or provenance.json')
    p.add_argument('--previous-case', help='case to read from a compact provenance index')
    p.add_argument('--retain', nargs='+', default=[], help='keep selected full output streams, or all')
    p.add_argument('--pack', nargs='+', default=[], help='save additional arms as verified .rgba.zst')
    p.add_argument('--phase-bin', type=Path, help='also measure complete-track cycles using a phase build')
    p.add_argument('--phase-matched', action='store_true', help='also normalize contrast for cycle metrics')
    p.add_argument('--repeat-truth', action='store_true', help='rerender and check every reference')
    p.add_argument('--skip-native', action='store_true', help='reuse a validated earlier comparison')
    a = p.parse_args()
    require(0 <= a.warm < a.frames and 4 <= a.spp <= 256 and math.isqrt(a.spp)**2 == a.spp,
            'expected a warm window and square samples per pixel')
    require('rgss' in a.patterns and len(set(a.patterns)) == len(a.patterns), 'use rgss once')
    require(not a.resize or (a.input != a.resize and 0 < a.change < a.frames),
            'need an in-motion resolution change')
    require(not a.skip_native or a.previous, 'native AA may only be skipped in a replay')
    require(not a.previous_case or a.previous, 'case requires a previous report')
    require(0 <= a.seed <= 2**32-1, 'invalid seed')
    require((a.scene == 'turbine') == bool(a.cycles), 'turbine requires a Cycles capture')
    if a.scene == 'turbine':
        require(not a.textures and not a.resize and a.bias == '0' and a.effect == 'base'
                and a.hud == 'hidden', 'fixed Cycles source contract')
        a.fps = float(a.fps)
        a.engine = cycles_capture.read_case(a)
    elif a.scene == 'station':
        require(a.textures is None, 'station uses a seeded procedural material')
    else:
        require(a.textures and a.textures.is_dir(), 'missing texture directory')
        require(a.effect == 'base' and a.hud != 'post', 'station-only option')
    require(not a.phase_matched or a.phase_bin, 'matched cycles need --phase-bin')
    if a.phase_bin:
        require(a.frames == 24 and a.warm == 12 and a.fps == 30 and not a.resize, 'expected 24-frame cycles')
        phase.verify_phase_build(a.phase_bin)
    a.bin, a.output = a.bin.resolve(), a.output.resolve()
    return a


def description(args):
    keys = ('scene', 'camera', 'hud', 'seed', 'input', 'display',
            'frames', 'warm', 'fps', 'spp', 'resize', 'change', 'bias')
    return {k: getattr(args, k) for k in keys + (('effect',) if args.scene == 'station' else ())}


def cuts(args):
    return args.frames // 2 if args.camera == 'cut' else -1


def timeline(args, pattern):
    parts = [(0, args.frames, args.input)]
    if args.resize:
        parts = [(0, args.change, args.input), (args.change, args.frames, args.resize)]
    return [Clip(*dims, *args.display, end-start, args.fps, pattern,
                 (0, cuts(args)-start) if start < cuts(args) < end else (0,), first=start)
            for start, end, dims in parts]


def numeric_bias(bias, clip):
    result = (math.log2(clip.iw / clip.ow) - (bias == 'amd') if bias in ('native', 'amd')
              else float(bias))
    require(-5 <= result <= 5, 'bad bias')
    return result


def render(args, clip, path, truth, native=False):
    bias = 0 if native else numeric_bias(args.bias, clip)
    if args.scene == 'turbine':
        cycles_capture.restore(args, clip, path, truth, native)
        return bias
    if args.scene == 'station':
        resets = {0}
        if args.camera == 'cut':
            resets.add(cuts(args))
        if args.resize:
            resets.add(args.change)
        full = Clip(clip.iw, clip.ih, *args.display, args.frames, args.fps,
                    clip.pattern, tuple(sorted(resets)))
        full.write(path)
        subprocess.run([args.bin / 'station', path, args.camera, str(args.seed), args.hud,
                        str(bias), str(int(truth)), str(4 if native else args.spp), args.effect,
                        str(int(native))], check=True)
        return bias
    cmd = [args.bin / 'render', args.textures.resolve(), path, args.scene, args.camera, str(args.frames),
           'inputs=1', 'witness=1', f'pattern={clip.pattern}', f'seed={args.seed}', f'hud={args.hud}',
           f'fps={args.fps}', f'in={clip.iw}x{clip.ih}', f'out={clip.ow}x{clip.oh}', f'bias={bias:.9g}',
           f'truth={int(truth)}', f'spp={4 if native else args.spp}']
    subprocess.run(cmd, check=True)
    labels = np.loadtxt(path / 'labels.txt', ndmin=2)
    require(labels.shape == (args.frames, 4), 'bad renderer timeline')
    for i in range(clip.frames):
        f = i + clip.first
        require(labels[f, 0] == f and max(abs(labels[f, 2:] - clip.offset(i))) <= 1e-6,
                'wrong renderer jitter convention')
    return bias


def check_reference(path, n):
    for name, stride in TRUTH.items():
        require((path / name).stat().st_size == n * stride, 'bad reference ' + name)
    # Verify round trip in regular blocks across the whole sequence. The
    # half-float witness may round the displayed value by one code.
    rgb = np.memmap(path / 'truth.rgb16f', '<f2', mode='r', shape=(n, 3))
    srgb = np.memmap(path / 'truth.rgba', 'u1', mode='r', shape=(n, 4))
    y = rgb[::131].astype('f4')
    require(np.isfinite(y).all() and 0 <= y.min() <= y.max() <= 1, 'bad radiance')
    enc = np.where(y <= .0031308, 12.92*y, 1.055*y**(1/2.4)-.055)
    require(np.max(abs(np.round(255*enc) - srgb[::131, :3])) <= 1, 'bad reference transfer')
    return {name: digest(path / name) for name in TRUTH}


def segment(path, folder, clip, total):
    """Extract one interval from an unchanged world timeline after a size change."""
    folder.mkdir()
    for name, bpp in INPUT.items():
        stride = clip.iw * clip.ih * bpp
        require((path / name).stat().st_size == total * stride, 'bad input size ' + name)
        if not clip.first and total == clip.frames:
            (path / name).replace(folder / name)
        else:
            with (path / name).open('rb') as src, (folder / name).open('xb') as dst:
                src.seek(clip.first * stride)
                for _ in range(clip.frames):
                    data = src.read(stride)
                    require(len(data) == stride, 'truncated interval')
                    dst.write(data)
    clip.write(folder)
    return clip.inspect(folder)


def save(path, report):
    tmp = path.with_suffix('.part')
    tmp.write_text(json.dumps(report, sort_keys=True, allow_nan=False) + '\n')
    tmp.replace(path)


def keep(args, name):
    return 'all' in args.retain or name in args.retain


def arms(args, pattern):
    if pattern == 'off':
        yield 'zero-center', None, 'all'
    if pattern == 'rgss':
        yield 'zero-current', None, 'all'
        yield 'zero-accum', None, 'all'
    for name in ('dlss', 'fsr4'):
        if getattr(args, name):
            yield name + '-' + pattern, name, 'all'
            if args.diagnostics and pattern == 'rgss':
                for signal in ('zero-motion', 'flat-depth', 'neither', 'unmasked'):
                    yield name + '-' + signal, name, signal


def replay(args, clip, source, work, name, provider, signal):
    if provider:
        info = run_vendor(args.bin, provider, getattr(args, provider), clip, source, work, signal)
    else:
        info = run_zero(args.bin, clip, source, work, name == 'zero-accum', args.sharp, args.grid,
                        args.recenter and name == 'zero-accum')
    image = work / 'out.rgba'
    if name == 'zero-current':
        centered = work / 'recentered.rgba'
        subprocess.run([args.bin / 'recenter', source / 'source.txt', image, centered], check=True)
        info['before_recenter_sha256'] = info.pop('rgba_sha256')
        info['rgba_sha256'] = verify_image(centered, clip)
        image = centered
    return image, info


def score(args, ref, path, name, trace):
    whole = Clip(*args.input, *args.display, args.frames, args.fps, 'off')
    world = None
    if args.hud == 'post' and name != 'native':
        world = verify_image(path, whole)
        composed = path.with_name('with_hud.rgba')
        subprocess.run([args.bin / 'station', 'overlay', path, composed,
                        *map(str, args.display), str(args.frames)], check=True)
        path = composed
    result = measure(args.bin / 'metrics', ref, path, whole, args.warm,
                     args.output / (name + '.jsonl'), cuts(args), args.change if args.resize else -1)
    result['sha256'] = verify_image(path, whole)
    result['segments'] = trace
    if world is not None:
        result['before_hud_sha256'] = world
    gpu = [us for part in trace for us in part.get('gpu_us', [])]
    if gpu:
        require(len(gpu) == args.frames, 'incomplete timing')
        result['gpu_us'] = dict(zip(('p50', 'p95', 'p99'),
                                   map(float, np.percentile(gpu[args.warm:], [50, 95, 99]))))
    if getattr(args, 'phase_bin', None) and name in phase.ARMS + phase.EXTRA:
        program = args.phase_bin / 'phase'
        result['cycles'] = phase.analyze(program, ref, path, *args.display, name,
                                         result['settled'], args.phase_matched)
        result['phase_sha256'] = digest(program)
    if keep(args, name):
        path.replace(args.output / (name + '.rgba'))
    elif name in getattr(args, 'pack', ()):
        result['packed_sha256'] = pack(path, args.output / (name + '.rgba.zst'), result['sha256'])
    s = result['settled']
    print(f"{name:22}  {s['mae']:.3f} MAE  {s['psnr']} dB  {s['flicker']} flicker", flush=True)
    return result

def main(args):
    args.output.mkdir(mode=0o700)
    report = {
        'schema': 1, 'complete': False, 'settings': description(args), 'build': load_build(args.bin),
        'driver': {n: digest(HERE / n) for n in ('clips.py', 'measure.py', 'run.py', 'previous.py')},
        'textures': tree(args.textures, '*.rgba') if args.textures else 'station-material-v1',
        'sources': {}, 'results': {},
    }
    if args.phase_bin:
        report['driver']['phase.py'] = digest(HERE / 'phase.py')
    if args.pack:
        report['driver']['streams.py'] = digest(HERE / 'streams.py')
    if args.scene == 'turbine':
        report['textures'] = 'turbine-mesh-v1'
        report['driver']['cycles_capture.py'] = digest(HERE / 'cycles_capture.py')
        report['engine'] = args.engine
    earlier = None
    if args.previous:
        earlier, sha = previous.read(args.previous, args.previous_case)
        settings = json.loads(json.dumps(report['settings']))
        require(earlier['settings'] == settings and
                earlier['textures'] == report['textures'], 'different replay scenario')
        if args.scene == 'turbine':
            require(earlier['engine'] == report['engine'], 'different engine capture')
        report['previous_report_sha256'] = sha
    save(args.output / 'report.json', report)
    n = args.frames * math.prod(args.display)
    with tempfile.TemporaryDirectory(dir=args.output) as temp:
        scratch = Path(temp)
        ref = scratch / 'reference'
        ref.mkdir()
        for pattern in args.patterns:
            clips = timeline(args, pattern)
            entries = report['sources'][pattern] = []
            with tempfile.TemporaryDirectory(dir=scratch) as td:
                data = Path(td)
                for i, clip in enumerate(clips):
                    first = 'reference' not in report
                    truth = first or args.repeat_truth
                    with tempfile.TemporaryDirectory(dir=data) as raw:
                        path = Path(raw)
                        bias = render(args, clip, path, truth)
                        if truth:
                            sha = check_reference(path, n)
                            if first:
                                if earlier:
                                    require(sha == earlier['reference'], 'different replay truth')
                                report['reference'] = sha
                                for name in TRUTH:
                                    (path / name).replace(ref / name)
                            else:
                                require(sha == report['reference'], 'truth changed with input choice')
                        files = segment(path, data / str(i), clip, args.frames)
                        if earlier:
                            require(files == earlier['sources'][pattern][i]['files'],
                                    'different replay inputs')
                        entries.append({'clip': asdict(clip), 'lod': bias, 'files': files})
                if not args.skip_native and 'native' not in report['results']:
                    native = Clip(*args.display, *args.display, args.frames, args.fps, 'off')
                    with tempfile.TemporaryDirectory(dir=scratch) as tmp:
                        path = Path(tmp)
                        render(args, native, path, True, native=True)
                        witness = check_reference(path, n)
                        for name in ('id.bin', 'instance.u32', 'flow.bin'):
                            require(witness[name] == report['reference'][name], 'different native world')
                        report['results']['native'] = score(args, ref, path / 'truth.rgba', 'native', [])
                save(args.output / 'report.json', report)
                for name, provider, signal in arms(args, pattern):
                    trace = []
                    with tempfile.TemporaryDirectory(dir=scratch) as td_output:
                        folder = Path(td_output)
                        combined = folder / 'all.rgba'
                        for i, clip in enumerate(clips):
                            tag = name + (f'-{i}' if args.resize else '')
                            image, part = replay(args, clip, data / str(i), folder / tag,
                                                 name, provider, signal)
                            trace.append(part)
                            for logfile in ('stdout.txt', 'stderr.txt', 'fsr4.log'):
                                log = folder / tag / logfile
                                if log.exists() and log.stat().st_size:
                                    log.replace(args.output / (tag + '-' + logfile))
                            if len(clips) > 1:
                                with combined.open('ab') as dst, image.open('rb') as src:
                                    shutil.copyfileobj(src, dst, 8 << 20)
                            else:
                                combined = image
                        report['results'][name] = score(args, ref, combined, name, trace)
                    save(args.output / 'report.json', report)
        if keep(args, 'truth'):
            for name in ('truth.rgba', 'truth.rgb16f'):
                (ref / name).replace(args.output / name)
    require(set(args.pack) <= set(report['results']), 'requested packed arm missing')
    report['complete'] = True
    save(args.output / 'report.json', report)


if __name__ == '__main__':
    main(parse())
