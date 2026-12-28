#!/usr/bin/env python3
"""In-process size changes, optics, exposure and jitter controls on the station walk."""
from argparse import ArgumentParser
from contextlib import ExitStack
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

from build import HERE, digest
from clips import Clip, load_build, require, run_zero, verify_image
from measure import measure
from run import check_reference, save
from transition_workers import ProviderClip, integrated, pack, zero

DISPLAY = (1920, 1080)
SIZES = ((1600, 900), (1201, 675), (960, 540))
CASES = {'fixed': SIZES[:1], 'odd': SIZES[1:2], 'half': SIZES[2:],
         'exposure': SIZES[:1], 'drs': SIZES}
SCHEDULES = {'hold': [slot for slot in (0, 1, 2, 0) for _ in range(12)],
             'fast': [0, 1, 0, 2] * 12}
OPTICS = {'seed': 7351, 'camera': 'walk', 'bias': 0, 'hud': 'blink', 'effect': 'base', 'fps': 30.}


def labels(case, pattern):
    kind = ProviderClip if pattern == 'ffx' else Clip
    return [kind(*size, *DISPLAY, 48 if case == 'drs' else 24, OPTICS['fps'],
                 'halton' if pattern == 'ffx' else pattern) for size in CASES[case]]


def paths(case):
    if case == 'drs':
        return SCHEDULES
    return {'fixed': [0]*24}


def render(exe, path, clip, reference=0):
    clip.write(path)
    output = subprocess.run([exe, path, OPTICS['camera'], str(OPTICS['seed']), OPTICS['hud'],
                             str(OPTICS['bias']), str(int(bool(reference))), str(reference or 4),
                             OPTICS['effect'], str(int(bool(reference)))],
                            check=True, text=True, stderr=subprocess.PIPE)
    require(output.stderr.startswith('Station GL '), 'missing renderer identification')
    return output.stderr.strip()


def by_frame(path, frames):
    stride, extra = divmod(path.stat().st_size, frames)
    require(not extra and stride, 'unaligned stream')
    with path.open('rb') as stream:
        return [hashlib.sha256(stream.read(stride)).hexdigest() for _ in range(frames)]


def vendor_arms(case, pattern):
    for prefix, slots in paths(case).items():
        for key in ('dlss', 'fsr4'):
            options = {'quality': True} if case == 'half' and key == 'dlss' else {}
            name = f'{prefix}-{key}-{pattern}'
            yield name, key, slots, options
            if pattern == 'rgss':
                if case == 'drs':
                    yield name + '-reset', key, slots, {'reset': True}
                if case in ('fixed', 'exposure'):
                    yield name + '-auto', key, slots, {'automatic': True}
                if case == 'fixed' and key == 'fsr4':
                    yield name + '-unit-fov', key, slots, {'fov': 1.}


def study(args):
    case, bins = args.case, args.bin.resolve()
    output = args.output.resolve()
    base = json.loads((HERE / 'evidence/scales/provenance.json').read_text())
    primary = case in ('fixed', 'half', 'odd')
    build = load_build(bins)
    exe = bins / ('station-ev' if case == 'exposure' else 'station')
    names = {'metrics', 'zero', exe.name}
    if case == 'drs':
        names.add('zero-drs')
    if not args.previous:
        names.update(('dlss-drs', 'fsr4-drs'))
    require(names <= set(build['bin_sha256']), 'missing transition build targets')
    replay = None
    settings = {**OPTICS, 'spp': args.spp, 'case': case, 'schedules': paths(case)}
    data = {'schema': 1, 'complete': False, 'settings': settings, 'build': build,
            'driver': {n: digest(HERE / n) for n in ('transitions.py', 'transition_workers.py',
                        'clips.py', 'measure.py', 'run.py')}, 'sources': {}, 'arms': {}}
    if args.previous:
        replay = json.loads(args.previous.read_text())
        require(replay['complete'] and replay['settings'] == settings and 'native' in replay['arms']
                and replay['build']['bin_sha256']['metrics'] == build['bin_sha256']['metrics']
                and replay['build']['bin_sha256'][exe.name] == build['bin_sha256'][exe.name],
                'different study, renderer or metric')
        data['previous_sha256'] = digest(args.previous)
    output.mkdir(mode=0o700)
    save(output / 'report.json', data)
    whole = labels(case, 'rgss')[0]
    target = Clip(*DISPLAY, *DISPLAY, whole.frames, whole.fps, 'off')
    patterns = ['rgss', 'off']
    if not replay and case in ('fixed', 'odd'):
        patterns += ['halton', 'ffx']

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        ref = root / 'reference'
        ref.mkdir()

        def score(name, image, info):
            require(name not in data['arms'] and info['rgba_sha256'] == verify_image(image, whole),
                    'missing or duplicate result')
            dest = output / (name + '.jsonl')
            # Keep temporal matches across size and brightness changes.
            # These are events on one continuous, independently rendered path.
            record = measure(bins / 'metrics', ref, image, whole, 12, dest)
            record.update(sha256=info['rgba_sha256'], trace=info, statistics=digest(dest))
            data['arms'][name] = record
            image.unlink()
            if image.parent != root:
                record['logs'] = {}
                for suffix in ('stdout.txt', 'stderr.txt', 'fsr4.log'):
                    path = image.parent / suffix
                    if path.exists():
                        shutil.copyfile(path, output / (name + '-' + suffix))
                        record['logs'][suffix] = digest(path)
            save(output / 'report.json', data)
            psnr = record['whole']['psnr']
            print(case, name, 'exact' if psnr is None else round(psnr, 4),
                  round(record['whole']['flicker'], 4), flush=True)

        if not replay:
            # Retain only the AA output while generating the denser reference.
            with tempfile.TemporaryDirectory(dir=root) as scratch:
                path = Path(scratch)
                aa_renderer = render(exe, path, target, 4)
                aa = check_reference(path, target.ow*target.oh*target.frames)
                (path / 'truth.rgba').replace(root / 'aa.rgba')
        data['renderer'] = render(exe, ref, target, args.spp)
        data['reference'] = check_reference(ref, target.ow*target.oh*target.frames)
        data['reference_frames'] = by_frame(ref / 'truth.rgba', whole.frames)
        if replay:
            for k in ('renderer', 'reference', 'reference_frames'):
                require(data[k] == replay[k], 'different reference ' + k)
        else:
            require(data['renderer'] == aa_renderer and
                    all(aa[k] == data['reference'][k] for k in ('flow.bin', 'id.bin', 'instance.u32')),
                    'AA follows a different camera')
            if primary:
                require(aa['truth.rgba'] == base['native'], 'different AA control')
            score('native', root / 'aa.rgba', {'rgba_sha256': aa['truth.rgba']})
        if primary and args.spp == 256:
            require(data['reference'] == base['reference'], 'different scale target')

        for pattern in patterns:
            clips = labels(case, pattern)
            data['sources'][pattern] = []
            sources = []
            with ExitStack() as stack:
                for i, clip in enumerate(clips):
                    # The large DRS source rolls may use a separate volume.
                    folder = args.source_temp if i != 1 and args.source_temp else root
                    path = Path(stack.enter_context(tempfile.TemporaryDirectory(dir=folder)))
                    require(render(exe, path, clip) == data['renderer'], 'different source renderer')
                    files = clip.inspect(path)
                    dim = f'{clip.iw}x{clip.ih}'
                    if primary and dim in base['captures'] and pattern != 'ffx':
                        require(files == base['captures'][dim]['files'][pattern], 'different scale input')
                    data['sources'][pattern].append(dict(size=[clip.iw, clip.ih], files=files,
                        color_frames=by_frame(path / 'in.rgba', clip.frames)))
                    sources.append((clip, path))
                if replay:
                    require(data['sources'][pattern] == replay['sources'][pattern], 'different source')
                else:
                    for name, provider, slots, options in vendor_arms(case, pattern):
                        folder = root / name
                        info = integrated(bins, provider, getattr(args, provider), sources,
                                          slots, folder, **options)
                        shutil.copyfile(folder.with_suffix('.txt'), output / (name + '-schedule.txt'))
                        score(name, folder / 'out.rgba', info)
                for (clip, path), item in zip(sources, data['sources'][pattern]):
                    require(clip.inspect(path) == item['files'], 'source modified by replay')
                if case == 'drs':
                    packed = root / pattern
                    pack(sources, packed)
                elif pattern in ('rgss', 'off'):
                    name = 'fixed-zero-' + pattern
                    info = run_zero(bins, clips[0], sources[0][1],
                                    root / name, pattern == 'rgss',
                                    recenter=args.recenter and pattern == 'rgss')
                    require(clips[0].inspect(sources[0][1]) == data['sources'][pattern][0]['files'],
                            'source modified by Zero')
                    score(name, root / name / 'out.rgba', info)
            if case == 'drs':
                sha = digest(packed / 'in.rgba')
                for prefix, slots in SCHEDULES.items():
                    name = f'{prefix}-zero-{pattern}'
                    bundle = root / (name + '-input')
                    bundle.mkdir()
                    os.link(packed / 'in.rgba', bundle / 'in.rgba')
                    info = zero(bins, clips, slots, bundle, root / name, args.recenter)
                    info['colors'] = digest(bundle / 'in.rgba')
                    require(info['colors'] == sha, 'indexed input changed')
                    score(name, root / name / 'out.rgba', info)
                    shutil.copyfile(bundle / 'ledger.txt', output / (name + '-ledger.txt'))
                    (bundle / 'in.rgba').unlink()
                (packed / 'in.rgba').unlink()
    require(load_build(bins) == build, 'tools changed')
    data['complete'] = True
    save(output / 'report.json', data)


if __name__ == '__main__':
    p = ArgumentParser(description=__doc__)
    p.add_argument('bin', type=Path)
    p.add_argument('case', choices=CASES)
    p.add_argument('output', type=Path)
    p.add_argument('--dlss', type=Path)
    p.add_argument('--fsr4', type=Path)
    p.add_argument('--source-temp', type=Path, help='optional second scratch area for extra inputs')
    p.add_argument('--spp', type=int, choices=(4, 256), default=256, help='use 4 for smoke tests only')
    p.add_argument('--previous', type=Path, help='earlier complete report.json for a Zero-only replay')
    p.add_argument('--recenter', action='store_true')
    opts = p.parse_args()
    require((opts.previous and not (opts.dlss or opts.fsr4)) or
            (not opts.previous and opts.dlss and opts.fsr4), 'both providers or an earlier report')
    study(opts)
