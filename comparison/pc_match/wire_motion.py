"""Compare observed post-motion to the display-center flow of a moving striped fixture."""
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
from wire_pair import SHAPES, SITES, centers
from wire_sites import WITNESS, edge, luma

SPEED = ('stop', 'low', 'fade', 'fast')
ERROR = ('lt0.5', '0.5-1.5', '1.5-4', 'ge4')
SOURCE = ('kept', 'lost', 'false-hit', 'changed')
MOVING = ('steady', 'small', 'shifted')
MEMORY = ('none', 'initial', 'multiple')
COUNTS = ('pixels', 'tracked', 'changed', 'added', 'removed', 'entered16', 'left16',
          'base_severe', 'new_severe', 'base_over16', 'new_over16')
WEIGHTS = ('truth2', 'flow2', 'error2', 'update2', 'base_y2', 'new_y2', 'base_t2', 'new_t2')
HEADER = ('group', 'bin', *COUNTS, 'truth', 'flow', 'error', 'update', 'base_y', 'new_y', 'base_t', 'new_t')


def velocity(uv):
    size = (uv*uv).sum(axis=1)
    return (size > .25).astype('i4') + (size > 2.25) + (size >= 16)


def group(key):
    active, sign, actual, estimate, error, source, shift, box = key
    prefix = 'fixture' if active else 'trail'
    yield 'total', prefix
    yield prefix + '-gate', SPEED[estimate]
    yield prefix + '-error', ERROR[error]
    yield prefix + '-projection', SOURCE[source]
    yield prefix + '-count', MEMORY[box]
    yield prefix + '-shift', MOVING[shift]
    yield prefix + '-motion', SPEED[actual] + '/' + SPEED[estimate]
    yield prefix + '-support', ERROR[error] + '/' + SOURCE[source]
    if active:
        yield 'edge-gate', SHAPES[sign] + '/' + SPEED[estimate]
        yield 'edge-error', SHAPES[sign] + '/' + ERROR[error]
        yield 'edge-count', SHAPES[sign] + '/' + MEMORY[box]
        yield 'estimate-error', SPEED[estimate] + '/' + ERROR[error]
        yield 'estimate-count', SPEED[estimate] + '/' + MEMORY[box]
        yield 'projection-count', SOURCE[source] + '/' + MEMORY[box]


def spot(x, y, uv, width, height, ids, kind, t, i):
    px, py = (x.astype('f4') + uv[:, 0], y.astype('f4') + uv[:, 1])
    valid = (px >= 0) & (px < width-1) & (py >= 0) & (py < height-1)
    px[~valid] = py[~valid] = 0
    prev = (py+.5).astype('i4')*width + (px+.5).astype('i4')
    same = valid & (ids[t-1, prev] == ids[t, i]) & (kind[t-1, prev] == kind[t, i])
    return px, py, same


def metrics(output, now, y0, t, prev, dx, dy, paired):
    e = luma(now) - y0
    taps = [luma(output[t-1, k]) - val for k, val in prev]
    delta = e - ((1-dy)*((1-dx)*taps[0]+dx*taps[1]) + dy*((1-dx)*taps[2]+dx*taps[3]))
    delta[~paired] = 0
    return e*e, delta*delta, abs(delta) >= 16


def trace(scene, shape, truth, flow, ids, kind, outputs, observations):
    width, height, iw, ih = shape
    _, low, high = SITES[scene]
    focus = (kind == 3) & (ids >= low) & (ids <= high)
    totals = defaultdict(lambda: np.zeros(len(WEIGHTS)+len(COUNTS)))
    for t in range(12, 24):
        i, screen, _ = centers(focus, ids, t)
        if not len(i):
            continue
        y, x = divmod(i, width)
        # src = uv * input - .5, cell = ivec2(src * .5 + .25).
        ix = (2*x+1)*iw//(4*width)
        iy = (2*y+1)*ih//(4*height)
        old, trial = [f[t-11, iy, ix].astype('f4') for f, _ in observations]
        count = observations[1][1][t-11, iy, ix, 3]
        memory = (count > 0).astype('i4') + (count > 12)
        real = flow[t, i].astype('f4')
        change = ((old-trial)**2).sum(axis=1)
        shift = (change > 0).astype('i4') + (change >= .25)
        error2 = ((trial-real)**2).sum(axis=1)
        error = np.digitize(error2, (.25, 2.25, 16))
        px, py, paired = spot(x, y, real, width, height, ids, kind, t, i)
        _, _, predicts = spot(x, y, trial, width, height, ids, kind, t, i)
        source = np.select((paired & predicts, paired, predicts), (0, 1, 2), 3)
        near = (i-(x > 0), i+(x < width-1), i-width*(y > 0), i+width*(y < height-1))
        target = edge(truth[t], i, near)
        sign = (target >= 12).astype('i4') + 2*(target <= -12)
        dims = (2, 3, 4, 4, 4, 4, 3, 3)
        keys = np.ravel_multi_index((screen < 3, sign, velocity(real), velocity(trial), error,
                                     source, shift, memory), dims)
        unique, inverse = np.unique(keys, return_inverse=True)
        rgb = truth[t, i, :3].astype('f4')
        y0 = luma(rgb)
        base, candidate = [image[t, i, :3].astype('f4') for image in outputs]
        diff = ((candidate - base)**2).sum(axis=1)
        severe, added = [abs(x-rgb).max(axis=1) >= 64 for x in (base, candidate)]
        a, b = px.astype('i4'), py.astype('i4')
        dx, dy = px - a.astype('f4'), py - b.astype('f4')
        j = b*width+a
        prev = [(k, luma(truth[t-1, k])) for k in (j, j+1, j+width, j+width+1)]

        e0, dt0, tail0 = metrics(outputs[0], base, y0, t, prev, dx, dy, paired)
        e1, dt1, tail1 = metrics(outputs[1], candidate, y0, t, prev, dx, dy, paired)
        values = (None, paired, diff > 0, added & ~severe, severe & ~added, tail1 & ~tail0, tail0 & ~tail1,
                  severe, added, tail0, tail1, (real*real).sum(axis=1), (trial*trial).sum(axis=1), error2,
                  diff/3, e0, e1, dt0, dt1)
        sums = np.stack([np.bincount(inverse, weights=v) for v in values], axis=1)
        for key, row in zip(unique, sums, strict=True):
            for label in group(np.unravel_index(key, dims)):
                totals[label] += row
    return totals

def records(totals):
    for (p, k), values in sorted(totals.items()):
        counts = values[:len(COUNTS)]
        n, valid = counts[:2]
        require(counts[3] - counts[4] == counts[8] - counts[7] and
                counts[5] - counts[6] == counts[10] - counts[9], 'different tail populations')
        terms = []
        for field, total in zip(WEIGHTS, values[len(COUNTS):], strict=True):
            count = valid if field in ('base_t2', 'new_t2') else n
            terms.append(math.sqrt(total/count) if count else None)
        yield [p, k, *map(int, counts), *terms]


def check(table, controls, names):
    original = {(row['bin'], row['arm']): row for row in controls if row['group'] == 'total'}
    for row in table:
        if row[0] != 'total':
            continue
        actual = dict(zip(HEADER, row, strict=True))
        for prefix, name in zip(('base', 'new'), names, strict=True):
            earlier = original[row[1], name]
            for k in ('pixels', 'tracked', 'changed', 'severe', 'over16'):
                key = prefix + '_' + k if k in ('severe', 'over16') else k
                require(int(earlier[k]) == actual[key], 'changed pixels or temporal support')
            for k, key in (('luma', prefix+'_y'), ('flicker', prefix+'_t')):
                require(math.isclose(float(earlier[k]), actual[key], rel_tol=1e-6), 'changed error statistic')
        for key in ('added', 'removed', 'entered16', 'left16'):
            require(actual[key] == int(original[row[1], names[1]][key]), 'different added tail')


def main(a):
    require(int(os.getenv('THOR_JOBS', '0')) >= 1, 'use host_slots.py')
    names = [k for k, _ in a.controllers]
    pair = a.pair / 'pair.json'
    path = a.state / 'observed.json'
    bins = a.bins / 'receipt.json'
    proof, obs, captures = [json.loads(p.read_text()) for p in (pair, path, bins)]
    scene, size = proof['scene'], proof['input']
    require(names == proof['controllers'] and obs['first'] == 11 and
            obs['scene'] == scene and obs['input'] == size and digest(bins) ==
            proof['bins_sha256'] == obs['bins_sha256'], 'mismatched controller or motion reading')
    entry = captures['sizes'][size]
    iw, ih = map(int, size.split('x'))
    refs = a.references if scene == 'station' else a.references / size / 'reference'
    source = a.pair / 'transitions.csv'
    require(digest(source) == proof['transitions_sha256'], 'wrong pair table')
    with source.open() as file:
        controls = list(csv.DictReader(file))
    a.output.mkdir(mode=0o700)
    with tempfile.TemporaryDirectory(dir=a.output) as tmp, ExitStack() as stack:
        def view(source, key, sha, dtype, shape, packed=None):
            path = stack.enter_context(checked(source, Path(tmp) / key, sha, packed))
            require(path.stat().st_size == math.prod(shape)*np.dtype(dtype).itemsize, 'incorrect map size')
            return np.memmap(path, dtype, mode='r', shape=shape)

        methods, states = [], []
        for name, root in a.controllers:
            report = root / size / 'report.json'
            state = obs['arms'][name]
            require(digest(report) == entry['reports'][name] and state['image'] == entry['images'][name]
                    and state['worker'] == captures['candidates'][name][0], 'different state worker')
            witness = json.loads(report.read_text())['reference']
            methods.append(view(root / size / 'zero-accum.rgba', name + '.rgba', state['image'], 'u1',
                                (24, 1920*1080, 4)))
            maps = []
            for key, dtype, lanes in (('flow', '<f2', 2), ('box', 'u1', 4)):
                base = name + '.' + key
                maps.append(view(a.state / base, base, state[key]['sha256'], dtype,
                                 (13, (ih+1)//2, (iw+1)//2, lanes), state[key]['packed_sha256']))
            states.append(maps)
        files = [view(refs / key, key, witness[key], dtype, (24, 1920*1080) + suffix)
                 for key, (dtype, suffix) in zip(WITNESS, (('u1', (4,)), ('<f2', (2,)), ('<u4', ()), ('u1', ())),
                                                strict=True)]
        rows = list(records(trace(scene, (1920, 1080, iw, ih), *files, methods, states)))
    check(rows, controls, names)
    table = a.output / 'motion.csv'
    write_table(table, HEADER, rows)
    info = {'schema': 1, 'scene': scene, 'input': size, 'controllers': names, 'pair_sha256': digest(pair),
            'observed_sha256': digest(path), 'bins_sha256': digest(bins),
            'script_sha256': digest(HERE / 'wire_motion.py'), 'motion_sha256': digest(table)}
    with (a.output / 'motion.json').open('x') as out:
        json.dump(info, out, indent=2, sort_keys=True)
        out.write('\n')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ('references', 'bins', 'pair', 'state', 'output'):
        parser.add_argument(key, type=Path)
    parser.add_argument('controllers', type=variant, nargs=2, metavar='NAME=PATH')
    main(parser.parse_args())
