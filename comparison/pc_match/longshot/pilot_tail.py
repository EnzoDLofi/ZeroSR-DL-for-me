"""Check which late severe changes survive either or both integrated upscalers on the public pilot."""
from argparse import ArgumentParser
from contextlib import ExitStack
import csv
import json
import math
import os
from pathlib import Path
from types import SimpleNamespace

import numpy as np

from compare import source_info
from instrument import HERE, digest, require
from isolated import local, plain
from motion_suite import recheck
from split import one_cpu, read_inputs
from support import PROXY, adjust, luma, source_proxy

ARMS = ('trial', 'dlss', 'fsr4', 'zero')
SPEED = ('<0.25', '0.25-1', '1-2', '2-3', '3-5', '5-8', '8-12', '12-16', '16+')


def pairs(t, clip, camera, motion, depth):
    """Independently reproduce the low-resolution depth and flow mask in consistency.cpp."""
    sx, sy = clip.ow / clip.iw, clip.oh / clip.ih
    def project(frame, x, y):
        _, jx, jy, _, near, far, _ = camera[frame]
        a = np.floor((x+.5)/sx + jx).astype('i')
        b = np.floor((y+.5)/sy + jy).astype('i')
        ok = (a >= 0) & (a < clip.iw) & (b >= 0) & (b < clip.ih)
        b, a = b.clip(0, clip.ih-1), a.clip(0, clip.iw-1)
        d = depth[frame, b, a].astype('f8')
        return b, a, ok, 1 / (d/near+(1-d)/far)

    y, x = np.ogrid[:clip.oh-1, :clip.ow-1]
    b, a, ok, z = project(t, x, y)
    dx = motion[t, b, a, 0].astype('f8')*sx
    dy = motion[t, b, a, 1].astype('f8')*sy
    u, v = x+dx, y+dy
    _, _, valid, prev = project(t-1, u, v)
    inside = (u >= 0) & (u < clip.ow-1) & (v >= 0) & (v < clip.oh-1)
    y, x = np.nonzero(ok & valid & inside & (np.maximum(z, prev) <= 1.05*np.minimum(z, prev)))
    u, v = u[y, x], v[y, x]
    i, j = u.astype('i'), v.astype('i')
    u, v = (u-i).astype('f'), (v-j).astype('f')

    def warp(last):
        upper = (1-u)*last[j, i]+u*last[j, i+1]
        lower = (1-u)*last[j+1, i]+u*last[j+1, i+1]
        return (1-v)*upper+v*lower
    return x, y, warp, dx[y, x], dy[y, x]


def gradients(image):
    p = np.pad(image, 1, mode='edge')
    a, b, c, d = p[1:-1, 2:], p[1:-1, :-2], p[2:, 1:-1], p[:-2, 1:-1]
    return np.maximum.reduce([abs(image-q) for q in (a, b, c, d)]), a-b, c-d


def groups(t, clip, camera, rgb, anchor, index):
    x, y, warp, dx, dy = index
    now, gx, gy = gradients(luma(anchor[t]))
    prior = gradients(luma(anchor[t-1]))[0]
    speed = np.hypot(dx, dy)
    speed_ids = np.searchsorted([.25, 1, 2, 3, 5, 8, 12, 16], speed, side='right')
    edge = now[y, x] >= 16
    both = edge & (warp(prior) >= 16)
    gx, gy = gx[y, x], gy[y, x]
    reliable = both & (speed >= .25) & (np.hypot(gx, gy) >= 16)
    across = abs(gx*dx+gy*dy) >= abs(gx*dy-gy*dx)
    u = (x+.5)/(clip.ow/clip.iw)+camera[t, 1]-.5
    v = (y+.5)/(clip.oh/clip.ih)+camera[t, 2]-.5
    proxy = source_proxy(rgb[t], u, v)
    return {'all': np.ones(len(x), bool), 'current-edge': edge, 'both-edges': both,
            'new-edge': edge & ~both, 'quiet': ~edge, 'across': reliable & across,
            'along': reliable & ~across, 'uncertain': both & ~reliable,
            **{f'speed/{k}': speed_ids == i for i, k in enumerate(SPEED)},
            **{f'edge-speed/{k}': edge & (speed_ids == i) for i, k in enumerate(SPEED)},
            **{f'color/{k}': proxy == i for i, k in enumerate(PROXY)}}


def votes(diffs, threshold):
    """Keep every overlap, including cases where a provider has the larger residual."""
    return sum((diffs[k] >= threshold).astype('u1') << i for i, k in enumerate(ARMS))


def coefficient(value):
    # split.cpp prints 16 significant digits after 18 bisections and a
    # final midpoint. Recover its exact binary coefficient before blending.
    exact = round(value * (1 << 19)) / (1 << 19)
    require(0 <= exact <= 1 and math.isclose(value, exact, rel_tol=1e-15, abs_tol=0),
            'unexpected smoothing fit')
    return exact


def collect(source, images, clip, record, folder, *, cycles=False, field=None):
    def load(path, dtype, channels, h, w):
        # Only checked()'s verified Cycles streams may use a temporary link.
        return np.memmap(path if cycles else plain(path), mode='r', dtype=dtype,
                         shape=(clip.frames, h, w, *channels))
    labels = np.loadtxt(source / 'source.txt', skiprows=1)
    rgb = load(source / 'in.rgba', 'u1', (4,), clip.ih, clip.iw)
    if cycles:
        from engine_split import pairs as engine_pairs
        flow = load(source / 'flow.bin', '<f2', (2,), clip.oh, clip.ow)
        classes = load(source / 'id.bin', 'u1', (), clip.oh, clip.ow)
        ids = load(source / 'instance.u32', '<u4', (), clip.oh, clip.ow)
        truth = load(source / 'truth.rgba', 'u1', (4,), clip.oh, clip.ow)
    else:
        flow = load(source / 'motion.rg16f', '<f2', (2,), clip.ih, clip.iw)
        depth = load(source / 'depth.r32f', '<f4', (), clip.ih, clip.iw)
    display = {name: load(images[name], 'u1', (4,), clip.oh, clip.ow) for name in (*ARMS, 'center')}
    checks = {}
    names = list(record['arms'])
    for line in (folder / 'split.txt').read_text().splitlines():
        tag, idx, mode, *row = line.split()
        if tag == 'pair':
            checks[names[int(idx)], mode, int(row[0])] = tuple(map(float, row[1:5]))
    modes = ('raw', 'split', 'exact')
    def frame(name, mode, t):
        pixels = luma(display[name][t])
        return pixels if mode == 'raw' else adjust(pixels, coefficient(record['arms'][name][mode]['alpha']))
    target = luma(truth[15]) if cycles else 0
    prev = {(k, m): frame(k, m, 15)-target for k in ARMS for m in modes}
    totals = {}
    for t in range(16, 24):
        if cycles:
            target = luma(truth[t])
            (y, x, j, i, u, v), _, pure = engine_pairs(t, clip, flow, classes, ids)
            def warp(last):
                upper = (1-u)*last[j, i]+u*last[j, i+1]
                lower = (1-u)*last[j+1, i]+u*last[j+1, i+1]
                return (1-v)*upper+v*lower
            index = x, y, warp, flow[t, y, x, 0].astype('f8'), flow[t, y, x, 1].astype('f8')
        else:
            index = pairs(t, clip, labels, flow, depth)
        x, y, warp, _, _ = index
        masks = groups(t, clip, labels, rgb, display['center'], index)
        if field:
            contrast = gradients(target if cycles else luma(display['center'][t]))[0]
            masks.update(field.masks(t, index, contrast[y, x]))
            accurate = masks['edge-error/under-0.25']
            for label in PROXY:
                masks['accurate/'+label] = accurate & masks['color/'+label]
            masks['accurate/both-edges'] = accurate & masks['both-edges']
        if cycles:
            masks.update(pure=pure, mixed=~pure)
            for value in np.unique(classes[t]):
                masks[f'class/{value}'] = classes[t, y, x] == value
        masks[f'frame/{t}'] = masks['all']
        for mode in modes:
            diffs = {}
            for name in ARMS:
                now = frame(name, mode, t)
                current = now[y, x]
                error = now-target
                d = diffs[name] = abs(error[y, x]-warp(prev[name, mode]))
                gradient = .5*(abs(current-now[y, x+1])+abs(current-now[y+1, x]))
                n, change, g, severe = checks[name, mode, t]
                observed = len(x), d.sum(dtype='f8'), gradient.sum(dtype='f8'), np.count_nonzero(d >= 16)
                require(observed[0] == n and observed[3] == severe and
                        math.isclose(observed[1], change, rel_tol=1e-12, abs_tol=1e-7) and
                        math.isclose(observed[2], g, rel_tol=1e-12, abs_tol=1e-7),
                        f'inconsistent {name} {mode} frame {t}: {observed} vs {(n, change, g, severe)}')
                prev[name, mode] = error
            for level in (16, 32):
                flags = votes(diffs, level)
                for key, mask in masks.items():
                    bucket = totals.setdefault((mode, level, key), np.zeros(16, dtype='i8'))
                    bucket += np.bincount(flags[mask], minlength=16)
    for mode in modes:
        for level in (16, 32):
            actual = totals[mode, level, 'all']
            region = record['arms']['trial'][mode]['regions']['all']['0']
            old, current = region[1:3] if level == 16 else region[5:7]
            require(actual.sum() == region[0] and actual[8:].sum() == old and actual[1::2].sum() == current,
                    'different threshold count')
            for prefix in ('speed/', 'color/', 'frame/'):
                binned = sum(v for (fit, limit, key), v in totals.items()
                             if fit == mode and limit == level and key.startswith(prefix))
                require(np.array_equal(binned, actual), 'different group population')
    return totals


def report_votes(totals, output, identity):
    table = output / 'votes.csv'
    with table.open('x', newline='') as f:
        writer = csv.writer(f, lineterminator='\n')
        writer.writerow(['fit', 'threshold', 'group', 'n', *range(16)])
        for key, counts in sorted(totals.items()):
            writer.writerow([*key, counts.sum(), *counts])
    result = {'bits_lsb_first': ARMS, **identity, 'votes': digest(table), 'source': digest(Path(__file__)),
              'proxy': digest(HERE / 'support.py'), 'mask': digest(HERE / 'engine_split.py')}
    path = output / 'report.json'
    with path.open('x') as f:
        json.dump(result, f, indent=2, allow_nan=False)
        f.write('\n')
    print('Verified temporal tails', digest(path))


def run(a):
    one_cpu()
    os.umask(0o077)
    for path in (a.archive, a.profile, a.output.parent):
        local(path)
    signed = HERE.parent / 'evidence/longshot/pilot.json'
    receipt = a.archive / 'pilot-witness.json'
    require(digest(plain(receipt)) == digest(signed), 'wrong game pilot')
    source = a.archive / 'pilot'
    _, clip = source_info(source)
    inputs = SimpleNamespace(source=source, reference=a.archive / 'replay-pilot', receipt=receipt,
                             candidate=[('trial', a.profile / 'trial')])
    images, _, hashes, proof = read_inputs(inputs)
    report = plain(a.profile / 'split.json')
    record = json.loads(report.read_text())['minimum']
    require(record['receipt_sha256'] == proof and record['truth'] is None and
            all(record['inputs'][name] == item for name, item in hashes.items()), 'mismatched profile')
    folder = a.profile / 'minimum'
    recheck(folder, record, True)
    with ExitStack() as stack:
        field = None
        if a.field:
            from field import replay
            field = replay(source, clip, a.field, hashes['trial'], stack)
        totals = collect(source, images, clip, record, folder, field=field)
        flow = field.summary() if field else None
    a.output.mkdir()
    report_votes(totals, a.output, {'trial': hashes['trial']['binary_sha256'], 'pilot': proof,
                                  'profile': digest(report), 'truth': None, 'flow': flow})


if __name__ == '__main__':
    parser = ArgumentParser(description=__doc__)
    for k in ('archive', 'profile', 'output'):
        parser.add_argument(k, type=Path)
    parser.add_argument('--field', type=Path, help='exact fixed worker for an isolated flow readback')
    run(parser.parse_args())
