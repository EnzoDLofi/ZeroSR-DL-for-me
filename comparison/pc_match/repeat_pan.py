"""Check temporal repeats during a pan without feeding scene motion to the reconstructor."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile

import numpy as np

from build import digest
from clips import require

PANEL = (768, 432)
PHASES = ((-.125, -.375), (.375, -.125), (-.375, .125), (.125, .375))
SHOTS = {'matched': (8., 8.), 'drift': (8., 8.125), 'reverse': (6., -6.)}
SIZES = ((512, 288), (384, 216), (455, 255))
REGIONS = ('anchor', 'flat', 'slats', 'tilted', 'double', 'bright', 'light', 'bias', 'panel')
FRAMES, WARM = 24, 12


def coverage(x, period, width, radius):
    """Mean of a periodic pulse train across a horizontal footprint of two radii."""
    def integral(end):
        turns, remainder = np.divmod(end, period)
        return turns * width + np.minimum(remainder, width)
    return (integral(x + radius) - integral(x - radius)) / (2. * radius)


def draw(shot, size, frame, observation):
    """Display-code chart. Widths, timing and local lighting are independent of the SR output."""
    pw, ph = PANEL
    w, h = size
    require(shot in SHOTS and 0 <= frame < FRAMES, 'unsupported shot or time')
    require(size in SIZES if observation else size == PANEL, 'bad source or reference geometry')
    pitch, velocity = SHOTS[shot]
    phase = frame % len(PHASES)
    dx, dy = PHASES[phase] if observation else (0., 0.)
    u = (np.arange(w) + .5) * (pw / w)
    v = (np.arange(h) + .5) * (ph / h)
    x = u - dx * pw / w + frame * velocity
    y = v[:, None] - dy * ph / h
    mask = (v // (ph // len(REGIONS))).astype('i')
    # Non-repeating detail above and below each band supplies independent motion cues.
    texture = 126. + 43. * np.sin(.259*x + .311*y) + 21. * np.cos(.121*x - .375*y)
    texture += 55. * np.cos(.763*x + .019*y) * np.sin(.69*y - .047*x)
    texture += 9. * np.sin(.117*y + .094*x)
    values = texture.copy()
    for i, label in enumerate(REGIONS):
        rows = (mask == i) & ((v % 48) > 6.) & ((v % 48) < 42.)
        y0 = y[rows]
        if label == 'anchor':
            continue
        if label in ('flat', 'slats', 'tilted', 'double', 'bright'):
            count, ink, slant, amplitude = {
                'flat': (1., 11., 0., 75.),
                'slats': (4., 2.5, 0., 75.),
                'tilted': (6., 1.45, .33, 75.),
                'double': (11., .9, -.15, 75.),
                'bright': (7., .75, .08, -97.),
            }[label]
            gap = 4. * pitch / count
            if observation:
                # Point sample the moving surface.
                mass = np.remainder(x + slant*y0, gap) < ink
            else:
                # Unit display footprint in x and four subrows in y.
                mass = sum(coverage(x + slant*(y0 + q), gap, ink, .5)
                           for q in (-.375, -.125, .125, .375)) * .25
            values[rows] = 126. + 4.*np.sin(.23*y0) + amplitude * (1. - 2.*mass)
        elif label in ('light', 'bias'):
            # The inputs in the two rows are identical in shape. Their intended targets differ.
            light = (-23., 17., -13., 19.)[phase]
            wavy = 3.*np.sin(.12*(y0 - i * 48.))
            values[rows] = 121. + wavy + (light if observation or label == 'light' else 0.)
        else:
            # A screen-aligned indicator changes and then disappears.
            icon = (u > 72.) & (u < pw - 72.) & (np.remainder(u, 17.) < 4.)
            if 15 <= frame < 19:
                icon = (u > 95.) & (u < pw - 96.) & (np.remainder(u, 17.) < 7.)
            if frame >= 19:
                icon[:] = False
            values[rows] = np.where(icon, 243., texture[rows])
    data = np.empty((h, w, 4), dtype='u1')
    data[:, :, :3] = np.clip(np.rint(values), 0, 255).astype('u1')[:, :, None]
    data[:, :, 3] = 255
    return data


def score(rgb, ref, speed):
    """Measure direct luma error and the change in that error along the actual pan."""
    shape = (FRAMES, PANEL[1], PANEL[0], 4)
    require(rgb.shape == ref.shape == shape and rgb.dtype == ref.dtype == np.uint8, 'expected RGBA8 sequence')
    table = {}
    for i, label in enumerate(REGIONS):
        area = np.s_[WARM:, i*48 + 12:i*48 + 36]
        error = rgb[area][..., :3].astype('f') - ref[area][..., :3]
        y = error @ np.array([.2126, .7152, .0722], 'f')
        disp = 0. if label in ('light', 'bias', 'panel') else speed
        offset = int(np.floor(disp))
        frac = disp - offset
        col = slice(32, PANEL[0] - 32)
        before = y[:-1, :, 32+offset:PANEL[0]-32+offset]
        next_col = y[:-1, :, 33+offset:PANEL[0]-31+offset]
        delta = y[1:, :, col] - ((1. - frac)*before + frac*next_col)
        def rms(data):
            return round(float(np.sqrt(np.mean(np.square(data, dtype='d')))), 6)
        table[label] = dict(error=rms(y[..., col]), change=rms(delta),
                            peak=max(rms(d) for d in delta),
                            severe=int(np.count_nonzero(np.abs(error[..., col, :]).max(-1) >= 64.)))
    return table


def frames(shot, size, observation):
    return np.stack([draw(shot, size, t, observation) for t in range(FRAMES)])


def receipt(data):
    return hashlib.sha256(data).hexdigest()


def replay(program, work, size, post):
    label = f'{size[0]}x{size[1]}'
    target = work/'output.rgba'
    args = [program, 'source.rgba', 'ledger.txt', target, 'size='+label, 'out=768x432',
            'temporal=1', 'grid=any', 'sharp=0.0', 'ms=33', 'post_motion='+str(int(post)), 'state=state']
    env = dict(os.environ, VK_LOADER_DEBUG='layer', VK_INSTANCE_LAYERS='VK_LAYER_KHRONOS_validation',
               VK_LAYER_ENABLES='VK_VALIDATION_FEATURE_ENABLE_SYNCHRONIZATION_VALIDATION_EXT')
    env.pop('ZERO_DIAGNOSTIC_FLOW', None)
    result = subprocess.run(args, cwd=work, env=env, capture_output=True, text=True, timeout=180)
    log = result.stderr + '\n' + result.stdout
    require(result.returncode == 0, 'replay failed: ' + log[-500:])
    require('Inserted device layer "VK_LAYER_KHRONOS_validation"' in log and
            not any(mark in log for mark in ('SYNC-HAZARD', 'Validation Error', 'VUID-',
                                               'ERROR | LAYER', 'diagnostic_flow')),
            'missing validation layer, validation failure or diagnostic input')
    states = [tuple(map(int, line.split()[1:])) for line in log.splitlines() if line.startswith('state_frame ')]
    require(len(states) == FRAMES and
            all(len(s) == 7 and s[:4] == (t, t, t % 4, 1) and 0 <= s[6] <= s[5] <= s[4] <= 1
                for t, s in enumerate(states)), 'changed accepted source')
    count = re.findall(r'^post_motion_sources=(\d+)$', log, re.M)
    if post:
        require(len(count) == 1 and 0 < int(count[0]) == sum(s[6] for s in states),
                'missing or inconsistent enhanced frames')
    else:
        require(not count and not any(s[6] for s in states), 'unexpected motion marker')
    image = np.fromfile(target, dtype='u1').reshape(FRAMES, PANEL[1], PANEL[0], 4)
    return image, dict(locks=sum(s[4] for s in states), post=int(count[0]) if count else 0,
                       state=receipt(json.dumps(states).encode()), output=receipt(image))


def run(shot, size, programs, reference, post=True):
    source = frames(shot, size, True)
    labels = ''.join(f'{i} {i%4} {PHASES[i%4][0]} {PHASES[i%4][1]}\n' for i in range(FRAMES)).encode()
    records = {}
    for name, program in programs.items():
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            source.tofile(work/'source.rgba')
            (work/'ledger.txt').write_bytes(labels)
            display, info = replay(program, work, size, post)
            require(digest(work/'source.rgba') == receipt(source) and digest(work/'ledger.txt') == receipt(labels),
                    'changed replay input')
        info['scores'] = score(display, reference, SHOTS[shot][1])
        records[name] = info
        print(shot, size, name, info['locks'], info['post'], info['output'][:12], flush=True)
    require(len({(q['locks'], q['post'], q['state']) for q in records.values()}) == 1,
            'changed phase delivery')
    if not post:
        require(len({q['output'] for q in records.values()}) == 1, 'ordinary replay changed')
    return dict(shot=shot, size=size, post=post, reference=receipt(reference),
                source=receipt(source), labels=receipt(labels), arms=records)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output', type=Path)
    parser.add_argument('--arm', nargs=2, metavar=('NAME', 'WORKER'), action='append', required=True)
    parser.add_argument('--quick', action='store_true', help='one matched 1.5x shot only')
    parser.add_argument('--ordinary', action='store_true', help='require equal images with motion off')
    args = parser.parse_args()
    programs = {k: Path(f).resolve() for k, f in args.arm}
    require(len(programs) == len(args.arm) >= 2 and all(re.fullmatch('[a-z0-9]+', k) for k in programs)
            and not args.output.exists(), 'expected at least two named workers and a fresh report')
    def pins():
        return {k: digest(f) for k, f in programs.items()}
    workers = pins()
    chart = digest(Path(__file__))
    cases = []
    for shot in (('matched',) if args.quick else SHOTS):
        reference = frames(shot, PANEL, False)
        for size in (SIZES[:1] if args.quick else SIZES):
            cases.append(run(shot, size, programs, reference, not args.ordinary))
    require(pins() == workers, 'worker changed')
    require(digest(Path(__file__)) == chart, 'chart changed')
    report = dict(schema=1, program=chart, workers=workers, cases=cases)
    with args.output.open('x') as stream:
        json.dump(report, stream, indent=2, allow_nan=False)
        stream.write('\n')
    print('Verified repeat chart', digest(args.output))


if __name__ == '__main__':
    main()
