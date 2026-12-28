"""Measure whether a striped foreground's true motion survives the tile search and selection steps."""
import argparse
import json
import os
import tempfile
from collections import defaultdict
from contextlib import ExitStack, contextmanager
from pathlib import Path

import numpy as np
from build import HERE, digest
from clips import require
from controllers import variant
from streams import checked
from summarize import write_table
from wire_pair import SHAPES, SITES
from wire_sites import WITNESS, edge

LEVELS = (.5, 1., 2.)
STAGES = ('smooth', 'fine', 'pick', 'coarse', 'near')
HEADER = ('group', 'stage', 'candidates', 'pixels', 'radius', 'covered', 'fraction',
          'covered_missed', 'absent_missed', 'selected', 'selected_fraction', 'x_only', 'y_only')


def cli():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ('references', 'bins', 'state', 'tiles', 'output'):
        parser.add_argument(key, type=Path)
    parser.add_argument('controllers', type=variant, nargs=2, metavar='NAME=PATH')
    return parser.parse_args()


@contextmanager
def assessment(a):
    require(int(os.getenv('THOR_JOBS', '0')) >= 1, 'use host_slots.py')
    bins, state, tiles = a.bins / 'receipt.json', a.state / 'observed.json', a.tiles / 'tiles.json'
    proof, obs, meta = [json.loads(p.read_text()) for p in (bins, state, tiles)]
    scene, size = meta['scene'], meta['input']
    names = [arm for arm, _ in a.controllers]
    require(meta['observed_sha256'] == digest(state) and meta['bins_sha256'] == digest(bins) and
            obs['bins_sha256'] == digest(bins) and meta['first'] == obs['first'] == 11 and
            meta['stages'] == ['smooth', 'coarse', 'pick', 'fine'] and
            meta['arm'] == names[1] and names[0] != names[1], 'different motion experiment')
    iw, ih = map(int, size.split('x'))
    hw, hh = (iw+1)//2, (ih+1)//2
    tw, th = (hw+7)//8, (hh+7)//8
    refs = a.references if scene == 'station' else a.references / size / 'reference'
    entry = proof['sizes'][size]
    info = {'schema': 1, 'scene': scene, 'input': size, 'controllers': names,
            'tiles_sha256': digest(tiles), 'script_sha256': digest(HERE / 'wire_support.py')}
    a.output.mkdir(mode=0o700)
    with tempfile.TemporaryDirectory(dir=a.output) as tmp, ExitStack() as stack:
        def view(source, key, sha, dtype, shape, packed=None):
            path = stack.enter_context(checked(source, Path(tmp) / key, sha, packed))
            require(path.stat().st_size == np.dtype(dtype).itemsize * np.prod(shape), 'bad ' + key)
            return np.memmap(path, dtype, mode='r', shape=shape)

        methods = []
        for name, folder in a.controllers:
            path = folder / size / 'report.json'
            require(digest(path) == entry['reports'][name], 'changed controller')
            report = json.loads(path.read_text())
            methods.append(view(folder / size / 'zero-accum.rgba', name+'.rgba', entry['images'][name], 'u1',
                                (24, 1920*1080, 4)))
        files = [view(refs / key, key, report['reference'][key], dtype, (24, 1920*1080)+suffix)
                 for key, (dtype, suffix) in zip(WITNESS, (('u1', (4,)), ('<f2', (2,)), ('<u4', ()), ('u1', ())),
                                                strict=True)]
        velocity = obs['arms'][names[1]]['flow']
        estimates = view(a.state / (names[1]+'.flow'), 'flow', velocity['sha256'], '<f2',
                         (13, hh, hw, 2), velocity['packed_sha256'])
        tiles = meta['source']['tiles.bin']
        grid = view(a.tiles / 'tiles.bin', 'tiles', tiles['sha256'], '<f2', (13, 4, th, tw, 4),
                    tiles['packed_sha256'])
        yield info, (scene, (1920, 1080, iw, ih), *files, methods, estimates, grid), view, meta


def stages(raw, shape):
    w, h, iw, ih = shape
    scale = np.array((w/((iw+1)//2), h/((ih+1)//2)), 'f4')
    smooth, coarse, pick, fine = raw.astype('f4')
    return {'smooth': smooth[..., :2], 'pick': pick[..., :2]*scale, 'fine': fine[..., :2],
            'coarse': coarse[..., :2]*scale, 'near': coarse[..., 2:]*scale}


def samples(scene, shape, truth, flow, ids, kind, outputs, estimates, grid):
    width, height, iw, ih = shape
    _, lo, hi = SITES[scene]
    for t in range(12, 24):
        i, = np.nonzero((ids[t] >= lo) & (ids[t] <= hi) & (kind[t] == 3))
        if not len(i):
            continue
        y, x = divmod(i, width)
        left, right = np.maximum(x-1, 0), np.minimum(x+1, width-1)
        top, bottom = np.maximum(y-1, 0), np.minimum(y+1, height-1)
        near = y*width+left, y*width+right, top*width+x, bottom*width+x
        identity = ids[t, i]
        inside = np.ones(len(i), dtype=bool)
        for yy in (top, y, bottom):
            for xx in (left, x, right):
                q = yy*width + xx
                inside &= (ids[t, q] == identity) & (kind[t, q] == 3)
        target = edge(truth[t], i, near)
        sign = (target >= 12).astype('i4') + 2*(target <= -12)
        actual = flow[t, i].astype('f4')
        occupied = truth[t, i, :3].astype('i4')
        old, new = [abs(test[t, i, :3] - occupied).max(axis=1) >= 64 for test in outputs]
        labels = 2*sign + inside + 6*(old.astype('i4') + 2*new)
        # jsr_acc_half.frag gathers the neighbors bracketing the half-resolution cell center.
        ix, iy = (2*x+1)*iw//(4*width), (2*y+1)*ih//(4*height)
        selected = estimates[t-11, iy, ix].astype('f4')
        tx, ty = (ix+.5)/8-.5, (iy+.5)/8-.5
        bx, by = np.floor(tx).astype('i4'), np.floor(ty).astype('i4')
        yield t, i, labels, actual, selected, bx, by, grid[t-11]


def categories(key):
    flag, code = divmod(key, 6)
    sign, inside = divmod(code, 2)
    area = 'interior' if inside else 'boundary'
    yield 'all'
    yield area
    yield area + '-' + SHAPES[sign]
    if flag in (1, 2, 3):
        yield ('', 'removed', 'added', 'persistent')[flag]


def reduce_bins(by_cell):
    result = defaultdict(lambda: np.zeros(by_cell.shape[1:]))
    for k, row in enumerate(by_cell):
        if row[0]:
            for tag in categories(k):
                result[tag] += row
    return result


def offsets(width):
    r = range(1-width//2, 1+width//2)
    return [(x, y) for y in r for x in r]


def nearest(values, actual, bx, by):
    """Squared endpoint, horizontal and vertical errors of the closest of four or sixteen tiles."""
    rows, cols = values.shape[:2]
    low = np.full((3, len(bx)), np.inf, 'f4')
    inner = offsets(2)
    outer = [v for v in offsets(4) if v not in inner]
    for layer, steps in ((4, inner), (16, outer)):
        for ox, oy in steps:
            pos = values[np.clip(by+oy, 0, rows-1), np.clip(bx+ox, 0, cols-1)]
            dx, dy = ((pos-actual)**2).T
            np.minimum(low[0], dx+dy, out=low[0])
            np.minimum(low[1], dx, out=low[1])
            np.minimum(low[2], dy, out=low[2])
        yield layer, low.copy()

def support(inputs):
    table = defaultdict(lambda: np.zeros((24, 7)))
    shape = inputs[1]
    for _, _, labels, real, chosen, bx, by, tiles in samples(*inputs):
        current = ((chosen-real)**2).sum(axis=1)
        pool = {}
        for name, values in stages(tiles, shape).items():
            for count, error in nearest(values, real, bx, by):
                if name in ('smooth', 'fine'):
                    pool[count] = np.minimum(pool.get(count, error), error)
                add(table, labels, name, count, error, current)
        for count, error in pool.items():
            add(table, labels, 'smooth+fine', 2*count, error, current)
    for key, cells in sorted(table.items()):
        for tag, row in sorted(reduce_bins(cells).items()):
            n, hits, missed, absent, picked, x, y = map(int, row)
            require(missed + absent + picked == n and missed <= hits <= min(x, y), 'inconsistent coverage')
            stage, count, radius = key
            yield [tag, stage, count, n, radius, hits, hits/n, missed, absent, picked, picked/n, x, y]


def add(table, labels, name, count, error, current):
    for radius in LEVELS:
        covered, x, y = error <= radius**2
        keep = current <= radius**2
        totals = (None, covered, covered & ~keep, ~covered & ~keep, keep, x, y)
        table[name, count, radius] += np.stack([np.bincount(labels, weights=v, minlength=24) for v in totals], axis=1)


def main(a):
    with assessment(a) as (info, inputs, _, _):
        rows = list(support(inputs))
    table = a.output / 'support.csv'
    write_table(table, HEADER, rows)
    info['support_sha256'] = digest(table)
    with (a.output / 'support.json').open('x') as out:
        json.dump(info, out, indent=2, sort_keys=True)
        out.write('\n')


if __name__ == '__main__':
    main(cli())
