"""Locate residual changes at actual Cycles input and reprojection footprints. CPU only."""
import argparse
import csv
import json
import math
import os
import resource
import tempfile
from contextlib import ExitStack
from pathlib import Path

import numpy as np
from engine_split import ARMS, CASES, RGSS, checked, luma, pairs, read_case, restore
from instrument import HERE, digest, require
from isolated import local, plain
from split import one_cpu

DIMS = (8, 4, 5, 5, 5, 4)
GROUPS = ('class', 'shape', 'input', 'prior_input', 'projection', 'proxy')
SUPPORT = ('none', 'minority', 'majority', 'all', 'outside')
SHAPE = ('interior', 'one_side', 'opposed_two', 'opposed_one')
PROXY = ('quiet', 'edge', 'ridge', 'strong_ridge')
PROJECTION = ('pure', 'mixed', 'partial_miss', 'unsupported', 'outside')
COLUMNS = ('pixels', 'spatial', 'spatial16', 'pairs', 'change', 'over16', 'over32', 'introduced', 'relieved')


def thickness(index):
    """How close are surfaces with a different center identity on opposing axes?"""
    padded = np.pad(index, 2, mode='edge')
    h, w = index.shape
    seen, opposed = [], []
    for radius in (1, 2):
        left, right, up, down = [padded[2+dy:2+dy+h, 2+dx:2+dx+w] != index for dy, dx in
                                 ((0, -radius), (0, radius), (-radius, 0), (radius, 0))]
        seen.append((left, right, up, down))
        a, b, c, d = [np.logical_or.reduce(axis) for axis in zip(*seen, strict=True)]
        opposed.append((a & b) | (c & d))
    return np.select((opposed[0], opposed[1], np.logical_or.reduce(seen[0])), (3, 2, 1), default=0)


def support(labels, u, v, identity):
    """Measure the fraction of bilinear weight on the queried instance and class."""
    x, y = np.floor(u).astype('i'), np.floor(v).astype('i')
    valid = (x >= 0) & (x+1 < labels.shape[1]) & (y >= 0) & (y+1 < labels.shape[0])
    a, b = u-x, v-y
    x = np.clip(x, 0, labels.shape[1]-2)
    y = np.clip(y, 0, labels.shape[0]-2)
    weight = sum(wx*wy*(labels[y+j, x+i] == identity)
                 for i, wx in enumerate((1-a, a)) for j, wy in enumerate((1-b, b)))
    return np.select((~valid, weight <= 1e-12, weight < .5-1e-12, weight < 1.-1e-12), (4, 0, 1, 2), default=3)


def source_proxy(image, u, v):
    """Nominal RGSS bilinear neighbors. No motion, depth, object ID or history."""
    value = .25*image[..., 0].astype('f')+.5*image[..., 1].astype('f')+.25*image[..., 2].astype('f')
    x, y = np.floor(u).astype('i'), np.floor(v).astype('i')
    a, b = (u-x).astype('f'), (v-y).astype('f')

    def sample(dx, dy):
        x0, x1 = (np.clip(x+dx+k, 0, value.shape[1]-1) for k in (0, 1))
        y0, y1 = (np.clip(y+dy+k, 0, value.shape[0]-1) for k in (0, 1))
        return (1-b)*((1-a)*value[y0, x0]+a*value[y0, x1])+b*((1-a)*value[y1, x0]+a*value[y1, x1])

    center = sample(0, 0)
    dx, ex, dy, ey = (center-sample(x, y) for x, y in ((-1, 0), (1, 0), (0, -1), (0, 1)))
    ridge = np.maximum.reduce((np.minimum(dx, ex), np.minimum(-dx, -ex),
                               np.minimum(dy, ey), np.minimum(-dy, -ey)))
    edge = np.maximum.reduce((abs(dx), abs(ex), abs(dy), abs(ey)))
    return np.select((ridge >= 24, ridge >= 8, edge >= 8), (3, 2, 1), default=0)


def classify(clip, t, flow, ids, classes, measured, colors):
    key = (ids[t] << 3) | classes[t]
    first = (ids[t-1] << 3) | classes[t-1]
    (y, x, j, i, u, v), groups, _ = pairs(t, clip, flow, classes, ids)
    ax, ay = np.meshgrid(np.arange(clip.ow), np.arange(clip.oh))
    px = ax+flow[t, ..., 0].astype('f8')
    py = ay+flow[t, ..., 1].astype('f8')

    def source(frame, sx, sy):
        jx, jy = RGSS[frame % 4]
        return support(measured[frame], (sx+.5)/(clip.ow/clip.iw)+jx-.5,
                       (sy+.5)/(clip.oh/clip.ih)+jy-.5, key)

    current = source(t, ax, ay)
    prior = source(t-1, px, py)
    high = support(first, px, py, key)
    status = np.full(key.shape, -1, dtype='i')
    for k, name in enumerate(('pure', 'mixed', 'id_changed', 'outside')):
        status[groups[name]] = k
    require(np.all(high[groups['pure']] == 3) and np.all(high[groups['mixed']] < 3),
            'mismatched full-resolution projection')
    status[status == 3] = 4
    status[(status == 2) & (high == 0)] = 3
    active = status >= 0
    jx, jy = RGSS[t % 4]
    proxy = source_proxy(colors[t], (ax+.5)/(clip.ow/clip.iw)+jx-.5, (ay+.5)/(clip.oh/clip.ih)+jy-.5)
    encoded = np.ravel_multi_index((classes[t], thickness(key), current, prior, np.maximum(0, status), proxy), DIMS)
    return encoded[active], active, encoded[y, x], (y, x, j, i, u, v)


def smooth(a):
    for _ in range(2):
        p = np.pad(a, ((0, 0), (2, 2)), mode='edge')
        a = ((p[:, :-4]+p[:, 4:]+4*(p[:, 1:-3]+p[:, 3:-1])+6*p[:, 2:-2])*(1/16)).T
    return a


def adjust(a, alpha):
    # Use double precision for the final mix, as in the C++ scorer.
    return (a.astype('f8')*(1-alpha)+smooth(a).astype('f8')*alpha).astype('f')


def collect(source, clip, labels, displays, mix):
    shape = (clip.frames, clip.oh, clip.ow)

    def read(path, dtype, channels=()):
        return np.memmap(path, dtype, mode='r', shape=(*shape, *channels))

    flow = read(source / 'flow.bin', '<f2', (2,))
    ids = read(source / 'instance.u32', '<u4')
    classes = read(source / 'id.bin', 'u1')
    measured = np.memmap(labels, '<u4', mode='r', shape=(clip.frames, clip.ih, clip.iw))
    colors = np.memmap(source / 'in.rgba', 'u1', mode='r', shape=(*measured.shape, 4))
    require(measured.min() >= 8, 'invalid input object')
    truth = read(source / 'truth.rgba', 'u1', (4,))
    video = {k: read(p, 'u1', (4,)) for k, p in displays.items()}
    n = math.prod(DIMS)
    counts = {(name, mode): np.zeros((n, len(COLUMNS)), dtype='f8')
              for name in video for mode in ('raw', 'minimum')}
    prev = {}
    for t in range(15, 24):
        target = luma(truth[t])
        if t > 15:
            a, mask, b, (y, x, j, i, u, v) = classify(clip, t, flow, ids, classes, measured, colors)
            spatial, paired = np.bincount(a, minlength=n), np.bincount(b, minlength=n)
        baseline = {}
        for name, stream in video.items():
            image = luma(stream[t])
            for mode in ('raw', 'minimum'):
                key = name, mode
                error = (image if mode == 'raw' else adjust(image, mix[name]))-target
                if t > 15:
                    current = np.abs(error[mask])
                    before = prev[key]
                    upper = (1-u)*before[j, i]+u*before[j, i+1]
                    lower = (1-u)*before[j+1, i]+u*before[j+1, i+1]
                    delta = np.abs(error[y, x]-((1-v)*upper+v*lower))
                    severe = delta >= 16
                    if name == 'zero':
                        baseline[mode] = severe
                    prior = baseline[mode]
                    histogram = counts[key]
                    histogram[:, 0] += spatial
                    histogram[:, 3] += paired
                    for channel, value in ((1, current), (2, current >= 16), (4, delta), (5, severe),
                                           (6, delta >= 32), (7, severe & ~prior), (8, prior & ~severe)):
                        histogram[:, channel] += np.bincount(a if channel < 3 else b, weights=value, minlength=n)
                prev[key] = error
    return counts


def check_histograms(counts, record):
    for (name, mode), table in counts.items():
        selection = record['minimum'] if mode == 'minimum' else record
        tags = selection['arms'][name]['exact' if mode == 'minimum' else 'raw']
        late = tags['late']
        n, error, large, m, change, severe, high, intro, gone = table.sum(axis=0)
        require(np.all(table[:, 5]-counts['zero', mode][:, 5] == table[:, 7]-table[:, 8]),
                'transition mismatch')
        require(m == late['n'] and severe == round(late['over16_ppm']*m/1e6) and
                math.isclose(change/m, late['change'], rel_tol=1e-11, abs_tol=1e-9),
                f'different {mode} temporal results for {name}')
        if name != 'zero':
            expected = tags['regions']['all']['0']
            require([intro, gone, high] == [expected[4], expected[3], expected[6]], 'different event counts')
        if mode == 'raw':
            regions = record['spatial'][name].values()
            require(n == sum(q['n'] for q in regions) and large == sum(q['over16'] for q in regions) and
                    math.isclose(error, math.fsum(q['n']*(q['mae'] or 0) for q in regions)),
                    'different raw spatial results')


def export(path, counts):
    with path.open('x') as dst:
        writer = csv.writer(dst, lineterminator='\n')
        writer.writerow(['arm', 'mode', *GROUPS, *COLUMNS])
        for (name, mode), table in counts.items():
            for index in np.flatnonzero(table[:, 0]):
                values = [v if k in (1, 4) else int(v) for k, v in enumerate(table[index])]
                writer.writerow([name, mode, *np.unravel_index(index, DIMS), *values])


def run(a):
    one_cpu()
    os.umask(0o077)
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    for path in (a.cache, a.replay, a.analysis, a.indices, a.output.parent):
        local(path)
        require(path.resolve() == path and (path == a.output.parent or not a.output.is_relative_to(path)),
                'use direct, separate paths')
    require(a.output.parent.stat().st_uid == os.getuid() and not a.output.parent.stat().st_mode & 0o077,
            'separate private directory required')
    analysis = plain(a.analysis / 'split.json')
    record = json.loads(analysis.read_text())
    require(a.cache.name == a.replay.name == record['scene'] and record['minimum'], 'wrong split')
    case = CASES[record['scene']]
    setup = argparse.Namespace(**case.settings(), cycles=a.cache)
    setup.engine = read_case(setup)
    original = plain(a.replay / 'report.json')
    indices = plain(a.indices / 'instances.json')
    witness = json.loads(indices.read_text())
    ids = plain(a.indices / 'input_index.u32')
    require(record['receipt_sha256'] == digest(original) and
            setup.engine['index_sha256'] == record['engine_sha256'] == witness['engine_sha256'] and
            witness['input_index_sha256'] == digest(ids) and witness['pass_sha256'] == digest(HERE / 'instance_pass.py')
            and witness['sources'] == setup.engine['sources']['rgss'], 'different renderer or identities')
    clip = case.clip('rgss')
    base = json.loads(original.read_text())
    target = record['minimum']['targets']['exact']
    mix = {k: v['exact']['alpha'] for k, v in record['minimum']['arms'].items()}
    require(all(abs(v['exact']['late']['gradient'] - target) < .0001
                for v in record['minimum']['arms'].values()), 'unmatched common target')
    a.output.mkdir()
    outputs = {}
    with tempfile.TemporaryDirectory(dir=a.output) as tmp, ExitStack() as stack:
        source = Path(tmp)
        restore(setup, clip, source, True)
        for name, entry in record['inputs'].items():
            if name in ARMS:
                tag = ARMS[name]
                shot = base['results'][tag]
                outputs[name] = stack.enter_context(checked(a.replay / (tag+'.rgba'), source / (tag+'.rgba'),
                                                             shot['sha256'], shot.get('packed_sha256')))
            else:
                require(name and name.isascii() and name.replace('-', '_').isidentifier(), 'invalid label')
                outputs[name] = plain(a.analysis / name / 'out.rgba')
            require(digest(outputs[name]) == entry['rgba_sha256'], 'different output ' + name)
        require(next(iter(outputs)) == 'zero', 'missing control')
        counts = collect(source, clip, ids, outputs, mix)
        check_histograms(counts, record)
        require(digest(ids) == witness['input_index_sha256'] and
                all(digest(f) == record['inputs'][k]['rgba_sha256'] for k, f in outputs.items()),
                'changed data during measurement')
    csv_path = a.output / 'support.csv'
    export(csv_path, counts)
    report = {'analysis_sha256': digest(analysis), 'instances_sha256': digest(indices), 'csv_sha256': digest(csv_path),
              'source_sha256': digest(HERE / 'support.py'), 'input_index_sha256': digest(ids),
              'gradient': target, 'scene': record['scene'], 'inputs': record['inputs'],
              'groups': {'shape': SHAPE, 'input': SUPPORT, 'prior_input': SUPPORT, 'projection': PROJECTION,
                         'proxy': PROXY}}
    with (a.output / 'support.json').open('x') as out:
        json.dump(report, out, indent=2, allow_nan=False)
        out.write('\n')
    print('PASS common pixels, raw and matched threshold transitions', report['csv_sha256'])


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for field in ('cache', 'replay', 'analysis', 'indices', 'output'):
        parser.add_argument(field, type=Path)
    run(parser.parse_args())
