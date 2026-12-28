"""Check each dynamic image, label and recovery point on all three replay paths."""
from dataclasses import replace
import hashlib
import math
import re
import shutil

from build import digest
from clips import Clip, radical, require, run_process, run_vendor, run_zero

# Station has a film height of 1080 and a focal length of 1230. The FFX
# descriptor takes the vertical field angle corresponding to that scale.
FOV = 2 * math.atan(540 / 1230)


class ProviderClip(Clip):
    """For these exact sizes the INT8 provider truncates the phase count."""
    @property
    def period(self):
        return int(8 * (self.ow / self.iw)**2)

    def offset(self, frame):
        n = (self.first + frame) % self.period + 1
        return radical(n, 2) - .5, radical(n, 3) - .5


def changes(slots):
    return tuple(f for f, slot in enumerate(slots) if not f or slot != slots[f-1])


def checked(clips, slots):
    require(0 < len(clips) <= 16, 'empty or oversized geometry set')
    first = clips[0]
    require(len(slots) == first.frames and
            set(slots) == set(range(len(clips))) and slots[0] == 0, 'incomplete size schedule')
    for c in clips:
        require(c.iw <= first.iw and c.ih <= first.ih and c.first == 0 and
                (c.ow, c.oh, c.frames, c.fps, c.pattern) ==
                (first.ow, first.oh, first.frames, first.fps, first.pattern) and
                c.resets == (0,), 'inconsistent camera timelines')
    return [clips[slot] for slot in slots]


def close(x, y, tol=1e-6):
    return abs(float(x) - y) <= tol


def check_labels(lines, clips, slots, automatic, query, quality, fov):
    active = checked(clips, slots)
    plan = f'plan {len(clips)} {int(automatic)} {int(query)} {int(quality)}'
    require([s for s in lines if s.startswith('plan ')] == [plan] and
            lines.count('signals all reactive 1') == 1, 'different plan or missing masks')
    sizes = [s.split()[1:] for s in lines if s.startswith('size ')]
    samples = [s.split()[1:] for s in lines if s.startswith('jitter ')]
    require(len(sizes) == len(active) and len(samples) == len(active)*query, 'missing sizes or jitter')
    for f, (size, clip) in enumerate(zip(sizes, active)):
        jx, jy = clip.offset(f)
        require(len(size) == 7 and list(map(int, size[:4])) == [f, slots[f], clip.iw, clip.ih] and
                close(size[4], jx) and close(size[5], jy) and close(size[6], fov),
                'wrong geometry, sample or FOV')
        if query:
            index, period, x, y = samples[f]
            require(isinstance(clip, ProviderClip) and int(index) == f and int(period) == clip.period and
                    close(x, jx) and close(y, jy), 'different provider jitter')


def check_ffx(log, active, resets, automatic, fov, count):
    # The provider samples a subset of all dispatches. In addition to the
    # adapter's complete trace verify every logged model and resource.
    contexts = re.findall(r'\[context\] created (.+)', log)
    mode = 'automatic' if automatic else 'external'
    require(len(contexts) == 1 and f'exposure={mode} depth=inverted motion_resolution=render'
            in contexts[0], 'different FFX exposure or geometry')
    entries = re.findall(r'\[dispatch\] index=(\d+) parameters (.+)', log)
    ids = [int(k) for k, s in entries]
    require(len(entries) == count and 0 < count <= len(active) and
            ids == sorted(set(ids)) and max(ids) < len(active), 'missing or duplicate model dispatch')
    for f, (_, params) in zip(ids, entries):
        c = active[f]
        size = f'{c.iw}x{c.ih}'
        pairs = dict(x.split('=', 1) for x in params.split())
        x, y = pairs['jitter'].split(',')
        jx, jy = c.offset(f)
        require(pairs['render'] == size and pairs['output_size'] == f'{c.ow}x{c.oh}' and
                pairs['reset'] == str(int(f in resets)) and pairs['mv_scale'] == '1,1' and
                close(pairs['pre_exposure'], 1.) and close(pairs['frame_time_ms'], 1000/c.fps, .001) and
                close(pairs['vertical_fov_radians'], fov) and close(x, jx) and close(y, jy),
                'inconsistent FFX parameters')
        masks = re.findall(rf'\[resource\] dispatch={f} role=optional-mask (.+)', log)
        require(len(masks) == 1 and f'backing_size={size} reactive=1 transparency=0' in masks[0],
                'bad FFX reactivity')
        exposure = re.findall(rf'\[resource\] dispatch={f} role=exposure present=(\w+)', log)
        require(exposure == ['no' if automatic else 'yes'], 'bad FFX exposure buffer')
        scales = re.findall(rf'\[constants\] dispatch={f} .*normalized_motion_scale=\[([^,]+),([^]]+)\]', log)
        require(len(scales) == 1 and close(scales[0][0], 1/c.iw, 1e-8) and
                close(scales[0][1], 1/c.ih, 1e-8), 'bad FFX motion normalization')
    return ids


def integrated(bins, provider, library, sources, slots, folder, *,
               reset=False, automatic=False, quality=False, fov=FOV):
    clips, paths = zip(*sources)
    active = checked(clips, slots)
    query = provider == 'fsr4' and isinstance(clips[0], ProviderClip)
    require(not quality or provider == 'dlss', 'only NGX has the Quality override')
    resets = changes(slots) if reset else (0,)
    plan = folder.with_suffix('.txt')
    with plan.open('x') as file:
        print('ZERO_SCHEDULE_2', int(automatic), int(query), int(quality), file=file)
        for f, slot in enumerate(slots):
            print(f, slot, int(f in resets), fov, file=file)

    def execute(out, args):
        worker, _, image, lib, _ = args
        lines = run_process(out, [worker.with_name(provider + '-drs'), plan, image, lib, *paths])
        check_labels(lines, clips, slots, automatic, query, quality, fov)
        return lines

    info = run_vendor(bins, provider, library, replace(clips[0], resets=resets),
                      paths[0], folder, execute=execute)
    info.update(resets=list(resets), schedule=digest(plan), fov=fov, automatic=automatic)
    if provider == 'fsr4':
        log = (folder / 'fsr4.log').read_text()
        info['checked_frames'] = check_ffx(log, active, resets, automatic, fov, info['model']['traced'])
        if query:
            info['queried_period'] = clips[0].period
    else:
        mode, w, h, minw, minh, maxw, maxh = map(int, info['settings'][0].split())
        require(not quality or mode == 2, 'NGX Quality unavailable')
        width, height = (w, h) if quality else (clips[0].iw, clips[0].ih)
        require((folder / 'stdout.txt').read_text().splitlines().count(f'capacity {width} {height}') == 1,
                'incorrect NGX capacity')
        info['capacity'] = [width, height]
        require(all(minw <= c.iw <= maxw and minh <= c.ih <= maxh for c in clips),
                'NGX geometry outside its supported range')
    return info


def pack(colors, bundle):
    # One full, timestamp-aligned render per geometry. Only RGBA is copied.
    bundle.mkdir()
    with (bundle / 'in.rgba').open('xb') as out:
        for c, path in colors:
            src = path / 'in.rgba'
            require(src.stat().st_size == 4*c.iw*c.ih*c.frames, 'bad indexed color size')
            with src.open('rb') as stream:
                shutil.copyfileobj(stream, out, 4 << 20)
    with (bundle / 'in.rgba').open('rb') as packed:
        for c, path in colors:
            h = hashlib.sha256()
            for _ in range(c.frames):
                h.update(packed.read(4*c.iw*c.ih))
            require(h.hexdigest() == digest(path / 'in.rgba'), 'changed indexed input')
        require(not packed.read(1), 'trailing indexed data')


def zero(bins, clips, slots, bundle, folder, recenter):
    active = checked(clips, slots)
    require(len(clips) > 1 and len(active) % 4 == 0, 'need whole indexed cycles')
    pattern = clips[0].pattern
    require(pattern in ('rgss', 'off'), 'unsupported Zero sequence')
    with (bundle / 'ledger.txt').open('x') as ledger:
        for f, (slot, clip) in enumerate(zip(slots, active)):
            print(f, slot, *clip.offset(f), file=ledger)

    def execute(out, args):
        # The live host runner can also exercise physical workers. Force
        # simulated time with the GPU only and no inherited launch options.
        sizes = ','.join(f'{c.iw}x{c.ih}' for c in clips)
        command = ['env', '-u', 'PACE', '-u', 'ZWORKER', '-u', 'ZLAST', 'ZOVERLAP=0', 'ZIMPORT=0',
                   f'ZSIZES={sizes}', 'ZINDEX=1', f'ZCYCLE={len(slots)}', bins / 'zero-drs', *args[1:]]
        return run_process(out, command)

    info = run_zero(bins, clips[0], bundle, folder, pattern == 'rgss',
                    recenter=recenter and pattern == 'rgss', execute=execute)
    trace = (folder / 'stderr.txt').read_text().splitlines()
    records = [list(map(int, s.split()[1:])) for s in trace if s.startswith('record ')]
    rates = [list(map(int, s.split()[1:])) for s in trace if s.startswith('rate ')]
    require(len(records) == len(rates) == len(active), 'incomplete Zero geometry trace')
    for f, c in enumerate(active):
        require(records[f][:3] == [f, c.iw, c.ih] and rates[f][0] == f and
                rates[f][2] == info['locked_total'][f], 'wrong size or lock count')
    info.update(record_us=[r[3] for r in records], ledger=digest(bundle / 'ledger.txt'))
    return info
