"""Separate texture inside thin instances from object boundaries on retained motion-bin inputs."""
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
from motion_bins import ARMS
from streams import checked
from summarize import write_table

TERMS = ('n', 'tracked', 'rgb2', 'severe', 'temporal2', 'over16', 'error', 'target2', 'cross')
SIGNS = ('neutral', 'bright', 'dark')
HEADER = ('input', 'arm', 'site', 'geometry', 'target', 'pixels', 'tracked', 'severe', 'over16',
          'psnr', 'flicker', 'bias', 'detail', 'temporal2')
WITNESS = ('truth.rgba', 'flow.bin', 'instance.u32', 'id.bin')


def luma(p):
    return np.float32(.299)*p[:, 0] + np.float32(.587)*p[:, 1] + np.float32(.114)*p[:, 2]


def edge(frame, i, near):
    return luma(frame[i]) - np.float32(.25)*sum(luma(frame[q]) for q in near)


def bins(truth, flow, ids, kind, outputs, width, height):
    """Independent sparse calculation over class-3 centers only. No interpolation of class labels."""
    max_id = 1023
    length = (max_id + 1)*6
    sums = {k: np.zeros((len(TERMS), length)) for k in outputs}
    for t in range(12, 24):
        i, = np.nonzero(kind[t] == 3)
        if not len(i):
            continue
        y, x = divmod(i, width)
        left, right = np.maximum(x-1, 0), np.minimum(x+1, width-1)
        top, bottom = np.maximum(y-1, 0), np.minimum(y+1, height-1)
        neighbors = y*width + left, y*width + right, top*width + x, bottom*width + x
        identity = ids[t, i]
        require(identity.max() <= max_id, 'unrecognized scene object')
        interior = np.ones(len(i), dtype=bool)
        for yy in (top, y, bottom):
            for xx in (left, x, right):
                q = yy*width + xx
                interior &= (ids[t, q] == identity) & (kind[t, q] == 3)
        high = edge(truth[t], i, neighbors)
        signed = (high >= 12).astype('i4') + 2*(high <= -12)
        index = 6*identity + 3*interior + signed
        # All arithmetic up to the reduction uses FP32 like the compiled scorer.
        u, v = flow[t, i].astype('f4').T
        px, py = x.astype('f4') + u, y.astype('f4') + v
        valid = (px >= 0) & (py >= 0) & (px < width-1) & (py < height-1)
        px[~valid] = py[~valid] = 0
        old = (py + .5).astype('i4')*width + (px + .5).astype('i4')
        valid &= (ids[t-1, old] == identity) & (kind[t-1, old] == 3)
        a, b = px.astype('i4'), py.astype('i4')
        dx, dy = px - a.astype('f4'), py - b.astype('f4')
        j = b*width + a
        target = truth[t, i]
        target_y = luma(target)
        old_luma = {q: luma(truth[t-1, j+q]) for q in (0, 1, width, width+1)}
        for name, image in outputs.items():
            delta = abs(image[t, i, :3].astype('i4') - target[:, :3])
            err = luma(image[t, i]) - target_y
            taps = [luma(image[t-1, j+q]) - y0 for q, y0 in old_luma.items()]
            change = err - ((1-dy)*((1-dx)*taps[0]+dx*taps[1]) + dy*((1-dx)*taps[2]+dx*taps[3]))
            change[~valid] = 0
            values = (None, valid, (delta*delta).sum(axis=1), delta.max(axis=1) >= 64,
                      change*change, abs(change) >= 16, err, high*high, high*edge(image[t], i, neighbors))
            for field, values_1d in zip(sums[name], values, strict=True):
                field += np.bincount(index, weights=values_1d, minlength=length)
    return sums


def check(sums, baseline):
    rows = {(r['arm'], r['group'], r['bin']): r for r in baseline}
    for arm, matrix in sums.items():
        for selection, key in ((matrix, ('class', 'wire')), (matrix.reshape(len(TERMS), -1, 2, 3)[:, :, 1, :],
                                                           ('wire-shape', 'interior'))):
            observed = selection.reshape(len(TERMS), -1).sum(axis=1)
            if observed[0] == 0:
                require((arm, *key) not in rows, 'missing group')
                continue
            known = rows[arm, *key]
            n, tracked, rgb2, severe, temporal, tail, signed, ht2, cross = observed
            require(n == int(known['pixels']) and tracked == int(known['tracked']) and
                    severe == int(known['p64']) and tail == sum(int(known[k]) for k in ('d16', 'd32', 'd64')),
                    'different sparse populations')
            for label, test in (('psnr', 10*math.log10(3*n*255**2/rgb2) if rgb2 else None),
                                ('flicker', math.sqrt(temporal/tracked) if tracked else None),
                                ('bias', signed/n), ('detail', cross/ht2 if ht2 else None)):
                require((test is None and not known[label]) or
                        (test is not None and math.isclose(test, float(known[label]), abs_tol=1e-6, rel_tol=1e-6)),
                        'different sparse ' + label)


def records(size, sums, *, collapse):
    for arm, matrix in sums.items():
        totals = defaultdict(lambda: np.zeros(len(TERMS)))
        for index in np.flatnonzero(matrix[0]):
            site, cell = divmod(int(index), 6)
            inside, sign = divmod(cell, 3)
            geometry = 'interior' if inside else 'boundary'
            row = matrix[:, index]
            site = 'all' if collapse else str(site)
            for target in (SIGNS[sign], 'all'):
                totals[site, geometry, target] += row
        for group, values in sorted(totals.items()):
            n, tracked, rgb2, severe, temporal, tail, error, ht2, cross = values
            yield [size, arm, *group, int(n), int(tracked), int(severe), int(tail),
                   10*math.log10(3*n*255**2/rgb2) if rgb2 else None,
                   math.sqrt(temporal/tracked) if tracked else None, error/n, cross/ht2 if ht2 else None, temporal]


def measure(a, size, receipt, scene):
    refs = a.references if scene == 'station' else a.references / size / 'reference'
    report = a.captures / size / 'report.json'
    require(digest(report) == receipt['baseline'], 'different baseline')
    witness = json.loads(report.read_text())['reference']
    members = {arm: a.captures / size / (arm + '.rgba') for arm in ARMS}
    for name, root in a.candidate:
        members[name] = root / size / 'zero-accum.rgba'
    require(members.keys() == receipt['images'].keys(), 'different controllers')
    with tempfile.TemporaryDirectory(dir=a.output) as tmp, ExitStack() as stack:
        def stream(path, key, sha, dtype='u1', channels=4):
            target = stack.enter_context(checked(path, Path(tmp) / key, sha))
            shape = (24, 1920*1080) + ((channels,) if channels > 1 else ())
            return np.memmap(target, dtype, mode='r', shape=shape)
        data = [stream(refs / key, key, witness[key], *fmt)
                for key, fmt in zip(WITNESS, (('u1', 4), ('<f2', 2), ('<u4', 1), ('u1', 1)), strict=True)]
        outputs = {n: stream(p, n + '.rgba', receipt['images'][n]) for n, p in members.items()}
        return bins(*data, outputs, 1920, 1080)


def run(a):
    require(int(os.getenv('THOR_JOBS', '0')) >= 1, 'use host_slots.py')
    require(len(a.candidate) <= 4 and len(dict(a.candidate)) == len(a.candidate)
            and not set(dict(a.candidate)).intersection((*ARMS, 'truth')), 'invalid alias')
    location = a.bins / 'receipt.json'
    proof = json.loads(location.read_text())
    histogram = a.bins / 'histograms.csv'
    require(digest(histogram) == proof['tables']['histograms'], 'changed histogram')
    with histogram.open() as src:
        populations = list(csv.DictReader(src))
    a.output.mkdir(mode=0o700)
    detailed, pooled = [], []
    for size, receipt in proof['sizes'].items():
        print('Checking', proof['scene'], size, flush=True)
        sums = measure(a, size, receipt, proof['scene'])
        check(sums, [r for r in populations if r['input'] == size])
        detailed.extend(records(size, sums, collapse=False))
        pooled.extend(records(size, sums, collapse=True))
    index = {'schema': 1, 'bins_sha256': digest(location), 'script_sha256': digest(HERE / 'wire_sites.py')}
    for name, table in (('instances', detailed), ('edges', pooled)):
        path = a.output / (name + '.csv')
        write_table(path, HEADER, table)
        index[name + '_sha256'] = digest(path)
    with (a.output / 'wire.json').open('x') as out:
        json.dump(index, out, indent=2, sort_keys=True)
        out.write('\n')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for field in ('captures', 'references', 'bins', 'output'):
        parser.add_argument(field, type=Path)
    parser.add_argument('--candidate', action='append', default=[], type=variant, metavar='NAME=PATH')
    run(parser.parse_args())
