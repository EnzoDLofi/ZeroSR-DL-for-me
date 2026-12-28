"""Compare two registered controllers on a moving striped fixture and where it recently passed."""
import argparse
import csv
import json
import math
import os
import tempfile
from collections import defaultdict
from contextlib import ExitStack
from pathlib import Path

import numpy as np
from build import HERE, digest
from clips import require
from controllers import variant
from streams import checked
from summarize import write_table
from wire_sites import WITNESS, edge, luma

SITES = {'station': ('rail', 13, 13), 'turbine': ('vertical-strips', 508, 516)}
FOOT = ('same', 'mixed', 'changed', 'outside')
SCREEN = ('same-id', 'switch-id', 'enter', 'exit1', 'exit2', 'exit3')
COLORS = ('muted', 'moderate', 'saturated')
SHAPES = ('neutral', 'bright', 'dark')
VELOCITY = ('lt0.5', '0.5-1.5', '1.5-4', '4-8', '8-16', 'ge16')
FEATURES = ('pixels', 'tracked', 'changed', 'target2', 'severe', 'over16', 'yerr', 'y2', 'rgb2',
            'grey2', 'temporal2', 'direction', 'pull', 'edge_cross', 'delta2', 'opposite',
            'added', 'removed', 'entered16', 'left16')
HEADER = ('group', 'bin', 'arm', 'pixels', 'tracked', 'changed', 'severe', 'over16',
          'bias', 'luma', 'rgb', 'grey', 'chroma', 'flicker', 'temporal2', 'pull', 'detail', 'update',
          'opposite', 'added', 'removed', 'entered16', 'left16')

def centers(focus, ids, t):
    """Current region or recently covered screen coordinates. Current wins, then the most recent hit."""
    i, = np.nonzero(focus[t] | focus[t-1] | focus[t-2] | focus[t-3])
    same = ids[t, i] == ids[t-1, i]
    lag = np.where(focus[t-1, i], 1, np.where(focus[t-2, i], 2, 3))
    state = np.where(focus[t, i], np.where(lag == 1, ~same, 2), 2+lag).astype('i4')
    return i, state, np.where(state < 3, 1, lag)


def project(key, phase):
    screen, history, interior, sign, color, speed = key
    side = 'fixture' if screen < 3 else 'trail'
    shape = 'interior' if interior else 'boundary'
    signed = shape + '/' + SHAPES[sign]
    yield 'total', side
    yield 'screen', SCREEN[screen]
    yield side + '-history', FOOT[history]
    yield side + '-target', signed
    yield side + '-color', COLORS[color]
    yield side + '-speed', VELOCITY[speed]
    yield side + '-phase', str(phase)
    yield 'screen-history', SCREEN[screen] + '/' + FOOT[history]
    if side == 'fixture':
        yield 'target-history', signed + '/' + FOOT[history]
        yield 'target-speed', signed + '/' + VELOCITY[speed]
        yield 'target-color', signed + '/' + COLORS[color]


def trace(truth, flow, ids, kind, outputs, width, height, scene):
    """Reduce paired maps on the same display support. Inputs already contain both completed methods."""
    _, first, last = SITES[scene]
    focus = (kind == 3) & (ids >= first) & (ids <= last)
    result = defaultdict(lambda: np.zeros((2, len(FEATURES))))
    require(len(outputs) == 2, 'need two controllers')
    for t in range(12, 24):
        i, screen, lag = centers(focus, ids, t)
        if not len(i):
            continue
        identity, cls = ids[t, i], kind[t, i]
        y, x = divmod(i, width)
        left, right = np.maximum(x-1, 0), np.minimum(x+1, width-1)
        top, bottom = np.maximum(y-1, 0), np.minimum(y+1, height-1)
        near = y*width + left, y*width + right, top*width + x, bottom*width + x
        inside = np.ones(len(i), dtype=bool)
        for yy in (top, y, bottom):
            for xx in (left, x, right):
                q = yy*width + xx
                inside &= (ids[t, q] == identity) & (kind[t, q] == cls)
        target = truth[t, i, :3].astype('f4')
        y0 = luma(target)
        high = edge(truth[t], i, near)
        sign = (high >= 12).astype('i4') + 2*(high <= -12)
        tint = np.digitize(np.ptp(target, axis=1), (12, 48))
        stale = truth[t-lag, i, :3].astype('f4') - target
        stale[(stale*stale).sum(axis=1) < 3*16**2] = 0
        u, v = flow[t, i].astype('f4').T
        speed = np.digitize(u*u + v*v, (.25, 2.25, 16, 64, 256))
        px, py = x.astype('f4') + u, y.astype('f4') + v
        valid = (px >= 0) & (py >= 0) & (px < width-1) & (py < height-1)
        px[~valid] = py[~valid] = 0
        j = (py + .5).astype('i4')*width + (px + .5).astype('i4')
        matched = valid & (ids[t-1, j] == identity) & (kind[t-1, j] == cls)
        ax, ay = px.astype('i4'), py.astype('i4')
        dx, dy = px - ax.astype('f4'), py - ay.astype('f4')
        k = ay*width + ax
        pure = matched.copy()
        weights = ((1-dx)*(1-dy), dx*(1-dy), (1-dx)*dy, dx*dy)
        previous = []
        for p, w in zip((k, k+1, k+width, k+width+1), weights, strict=True):
            pure &= (w == 0) | ((ids[t-1, p] == identity) & (kind[t-1, p] == cls))
            previous.append((p, luma(truth[t-1, p])))
        history = np.select((pure, matched, valid), (0, 1, 2), 3)
        shape = (len(SCREEN), len(FOOT), 2, len(SHAPES), len(COLORS), len(VELOCITY))
        keys = np.ravel_multi_index((screen, history, inside, sign, tint, speed), shape)
        unique, inverse = np.unique(keys, return_inverse=True)
        values = np.zeros((len(unique), 2, len(FEATURES)))
        base = outputs[0][t, i, :3].astype('f4')
        changed = (base != outputs[1][t, i, :3]).any(axis=1)
        for m, image in enumerate(outputs):
            test = image[t, i, :3].astype('f4')
            diff = test - target
            e = luma(test) - y0
            h = edge(image[t], i, near)
            taps = [luma(image[t-1, p]) - ref for p, ref in previous]
            dt = e - ((1-dy)*((1-dx)*taps[0]+dx*taps[1]) + dy*((1-dx)*taps[2]+dx*taps[3]))
            dt[~matched] = 0
            severe = abs(diff).max(axis=1) >= 64
            tail = abs(dt) >= 16
            if not m:
                s0, d0 = severe, tail
            factors = (None, matched, changed, high*high, severe, tail, e, e*e,
                       (diff*diff).sum(axis=1), diff.sum(axis=1).astype('f8')**2 / 3,
                       dt*dt, (stale*stale).sum(axis=1), (stale*diff).sum(axis=1), high*h,
                       ((test-base)**2).sum(axis=1), (h*high < 0) & (sign != 0),
                       severe & ~s0, s0 & ~severe, tail & ~d0, d0 & ~tail)
            for j, data in enumerate(factors):
                values[:, m, j] = np.bincount(inverse, weights=data)
        for key, value in zip(unique, values, strict=True):
            for name in project(np.unravel_index(key, shape), t % 4):
                result[name] += value
    return result

def records(totals, names):
    for key, raw in sorted(totals.items()):
        first, second = raw
        for col in ('pixels', 'tracked', 'changed'):
            require(first[FEATURES.index(col)] == second[FEATURES.index(col)], 'different population')
        for label, added, removed in (('severe', 'added', 'removed'), ('over16', 'entered16', 'left16')):
            require(second[FEATURES.index(label)]-first[FEATURES.index(label)] ==
                    second[FEATURES.index(added)]-second[FEATURES.index(removed)], 'wrong tail difference')
        for name, item in zip(names, raw, strict=True):
            v = dict(zip(FEATURES, item, strict=True))
            n, valid = v['pixels'], v['tracked']
            yield [*key, name, int(n), int(valid), int(v['changed']), int(v['severe']), int(v['over16']),
                   v['yerr']/n, math.sqrt(v['y2']/n), math.sqrt(v['rgb2']/(3*n)),
                   math.sqrt(v['grey2']/(3*n)), math.sqrt(max(0, v['rgb2']-v['grey2'])/(3*n)),
                   math.sqrt(v['temporal2']/valid) if valid else None, v['temporal2'],
                   v['pull']/v['direction'] if v['direction'] else None,
                   v['edge_cross']/v['target2'] if v['target2'] else None, math.sqrt(v['delta2']/(3*n)),
                   *(int(v[k]) for k in ('opposite', 'added', 'removed', 'entered16', 'left16'))]


def verify(totals, names, scene, regions):
    for name, row in zip(names, totals['total', 'fixture'], strict=True):
        expected = [r for r in regions if r['region'] == SITES[scene][0] and r['arm'] == name]
        require(bool(expected), 'no fixture match')
        for k in ('pixels', 'tracked', 'severe', 'over16', 'temporal2'):
            observed = row[FEATURES.index(k)]
            require(math.isclose(observed, sum(float(r[k]) for r in expected), rel_tol=2e-6),
                    'wrong fixture ' + k)


def main(a):
    require(int(os.getenv('THOR_JOBS', '0')) >= 1, 'use host_slots.py')
    names = tuple(k for k, _ in a.controllers)
    require(len(set(names)) == 2, 'need distinct controller names')
    receipt = a.bins / 'receipt.json'
    proof = json.loads(receipt.read_text())
    scene = proof['scene']
    size = a.size
    entry = proof['sizes'][size]
    require(all(k in proof['candidates'] for k in names), 'unregistered controller')
    refs = a.references if scene == 'station' else a.references / size / 'reference'
    prior = None
    for name, root in a.controllers:
        path = root / size / 'report.json'
        require(digest(path) == entry['reports'][name], 'different report')
        record = json.loads(path.read_text())
        witness = record['reference']
        require(prior is None or prior == witness, 'different target')
        prior = witness
    a.output.mkdir(mode=0o700)
    with tempfile.TemporaryDirectory(dir=a.output) as tmp, ExitStack() as stack:
        def view(source, key, sha, dtype='u1', lanes=4):
            path = stack.enter_context(checked(source, Path(tmp) / key, sha))
            require(path.stat().st_size == 24*1920*1080*lanes*np.dtype(dtype).itemsize, 'wrong buffer size')
            shape = (24, 1920*1080) + ((lanes,) if lanes > 1 else ())
            return np.memmap(path, dtype, mode='r', shape=shape)
        files = [view(refs / key, key, prior[key], *fmt)
                 for key, fmt in zip(WITNESS, (('u1', 4), ('<f2', 2), ('<u4', 1), ('u1', 1)), strict=True)]
        methods = [view(root / size / 'zero-accum.rgba', name+'.rgba', entry['images'][name])
                   for name, root in a.controllers]
        totals = trace(*files, methods, 1920, 1080, scene)
    with a.regions.open() as stream:
        verify(totals, names, scene, [row for row in csv.DictReader(stream) if row['input'] == size])
    table = a.output / 'transitions.csv'
    write_table(table, HEADER, list(records(totals, names)))
    info = {'schema': 1, 'scene': scene, 'input': size, 'controllers': names,
            'regions_sha256': digest(a.regions), 'bins_sha256': digest(receipt),
            'script_sha256': digest(HERE / 'wire_pair.py'), 'transitions_sha256': digest(table)}
    with (a.output / 'pair.json').open('x') as out:
        json.dump(info, out, indent=2, sort_keys=True)
        out.write('\n')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for field in ('references', 'bins', 'regions', 'output'):
        parser.add_argument(field, type=Path)
    parser.add_argument('size', help='one registered source size')
    parser.add_argument('controllers', type=variant, nargs=2, metavar='NAME=PATH')
    main(parser.parse_args())
