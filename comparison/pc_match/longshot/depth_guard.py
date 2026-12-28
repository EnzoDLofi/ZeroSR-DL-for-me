"""Audit the input-depth rejection rule against Cycles display identities, without a GPU."""
from argparse import ArgumentParser
import csv
import hashlib
import json
import os
from pathlib import Path
import subprocess

import numpy as np

from engine_split import CASES, RGSS, luma, one_cpu
from field import decode
from instrument import HERE, digest, require
from isolated import local, plain
from summarize import write_table

EVIDENCE = HERE.parent / 'evidence'
LEVELS = (.01, .025, .05, .1, .2)


def masks(x, y, flow, classes, ids, truth, t):
    """Mirror metrics.cpp in float32, including its last-pixel exclusion and high-contrast exposure rule."""
    h, w = classes.shape[1:]
    u = x + flow[..., 0]
    v = y + flow[..., 1]
    inside = (u >= 0) & (v >= 0) & (u < w-1) & (v < h-1)
    i, j = (u+.5).astype('i').clip(0, w-1), (v+.5).astype('i').clip(0, h-1)
    label = classes[t]
    prior = classes[t-1, j, i]
    same = inside & (prior == label) & (ids[t-1, j, i] == ids[t])
    changed = inside & ~same
    background = (label == 0) | (label == 1) | (label == 7)
    reveal = changed & background & (prior >= 2) & (prior <= 5)
    gap = np.abs(luma(truth[t-1])[j, i] - luma(truth[t]))
    return {'same': same, 'changed': changed, 'revealed': reveal & (gap >= 16), 'outside': ~inside}


def location(clip, t, x, y):
    """Nearest shifted render sample at a zero-based display center coordinate."""
    dx, dy = RGSS[t % 4]
    i = np.floor((x+.5)*np.float32(clip.iw/clip.ow) + dx).astype('i')
    j = np.floor((y+.5)*np.float32(clip.ih/clip.oh) + dy).astype('i')
    return j.clip(0, clip.ih-1), i.clip(0, clip.iw-1)


def rejected(a, b, fraction):
    return np.abs(a-b) > np.float32(fraction)*np.maximum(a, b)


def scene(root, name, capture, state=None):
    clip = CASES[name].clip('rgss')
    h, w = clip.oh, clip.ow
    y, x = np.arange(h, dtype='f')[:, None], np.arange(w, dtype='f')[None]
    lo = capture['sources']['rgss'][0]['files']
    hi = capture['reference']

    def load(file, kind, channels=(), render=False):
        group = 'rgss' if render else 'reference'
        path = plain(root / name / group / (file + '.zst'))
        raw = subprocess.check_output(['zstd', '-q', '-d', '-c', path])
        require(hashlib.sha256(raw).hexdigest() == (lo if render else hi)[file], 'changed input ' + file)
        dims = (clip.ih, clip.iw) if render else (h, w)
        return np.frombuffer(raw, dtype=kind).reshape(clip.frames, *dims, *channels)

    depth = load('depth.r32f', '<f4', render=True)
    render = load('motion.rg16f', '<f2', (2,), render=True)
    flow = load('flow.bin', '<f2', (2,))
    classes = load('id.bin', 'u1')
    ids = load('instance.u32', '<u4')
    truth = load('truth.rgba', 'u1', (4,))
    require(np.isfinite(depth).all() and depth.min() > 0 and depth.max() <= 1, 'invalid reversed depth')
    if state:
        expected = json.loads((EVIDENCE / 'qualification/bounds.json').read_text())['motion']['flow'][name]
        require(digest(plain(state)) == expected['state'], 'different R7 flow capture')
        samples, _ = decode(state, clip)
        cy = ((y+.5) * np.float32(clip.ih/(2*h))).astype('i')
        cx = ((x+.5) * np.float32(clip.iw/(2*w))).astype('i')
    totals = {}
    for t in range(12, 24):
        exact = flow[t].astype('f')
        groups = masks(x, y, exact, classes, ids, truth, t)
        j, i = location(clip, t, x, y)
        vectors = {'display': exact, 'render': render[t, j, i].astype('f') * np.array(
            [w/clip.iw, h/clip.ih], dtype='f')}
        if state:
            vectors['estimated'] = samples[t, cy, cx].astype('f')
        a = depth[t, j, i]
        for method, vel in vectors.items():
            require(np.isfinite(vel).all(), 'non-finite motion field')
            py, px = location(clip, t-1, x+vel[..., 0], y+vel[..., 1])
            b = depth[t-1, py, px]
            for level in LEVELS:
                test = rejected(a, b, level)
                for key, group in groups.items():
                    record = totals.setdefault((method, level, key), [0, 0])
                    record[0] += int(np.count_nonzero(group))
                    record[1] += int(np.count_nonzero(group & test))
    return totals


def run(a):
    os.umask(0o077)
    one_cpu()
    local(a.cache)
    local(a.output.parent)
    captures = json.loads((EVIDENCE / 'turbine/provenance.json').read_text())['captures']

    def counts(file, field):
        with (EVIDENCE / 'turbine' / file).open() as rows:
            return {r['case']: int(r[field]) for r in csv.DictReader(rows)
                    if r['arm'] == 'zero-accum' and r.get('age', '0') == '0'}

    tracked = counts('quality.csv', 'tracked')
    exposed = counts('exposure.csv', 'pixels')
    rows = []
    for name in CASES:
        state = getattr(a, name.split('-')[1], None)
        totals = scene(a.cache, name, captures[name], state)
        for (method, level, mask), (n, hits) in sorted(totals.items()):
            if mask in ('same', 'revealed'):
                require(n == (tracked if mask == 'same' else exposed)[name], 'inconsistent visibility mask')
            rows.append([name, method, level, mask, n, hits, hits/n if n else None])
        print('Verified masks', name, tracked[name], exposed[name], flush=True)
    write_table(a.output, ['scene', 'motion', 'threshold', 'mask', 'count', 'rejected', 'fraction'], rows)
    print('Verified depth masks', digest(a.output))


if __name__ == '__main__':
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('cache', type=Path)
    parser.add_argument('output', type=Path)
    for key in ('pan', 'walk'):
        parser.add_argument('--' + key, type=Path, help='optional R7 state stream for this trajectory')
    run(parser.parse_args())
