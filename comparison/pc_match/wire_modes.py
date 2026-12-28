"""Can motion-only peaks identify the missing foreground vector without RGB or geometry?"""
import json
from collections import defaultdict

import numpy as np
from build import HERE, digest
from clips import require
from summarize import write_table
from wire_support import LEVELS, assessment, cli, offsets, reduce_bins, samples

HEADER = ('group', 'stage', 'scope', 'weight', 'axis', 'rank', 'radius', 'pixels', 'hits', 'fraction',
          'new_hits', 'supported', 'mass', 'selected', 'rescued', 'lost')
WINDOW = 1.25
PEAKS = 3


def confidence(raw, stage):
    if stage == 'smooth':
        # Z is the neighborhood's lost-motion likelihood.
        return np.clip(1-raw[..., 2], .01, 1)
    # Same dependence on residual Z and information W as jsr_acc_smooth.frag.
    return (np.maximum(raw[..., 3], 0) + 1.e-4) / (raw[..., 2]**2 + 4.e-4)


def neighborhoods(bx, by, raw):
    h, w = raw.shape[:2]
    key = (by+1)*(w+1) + (bx+1)
    cells, restore = np.unique(key, return_inverse=True)
    y, x = divmod(cells, w+1)
    shift = np.array(offsets(4))
    u, v = x[:, None]-1+shift[:, 0], y[:, None]-1+shift[:, 1]
    valid = (u >= 0) & (v >= 0) & (u < w) & (v < h)
    return raw[np.clip(v, 0, h-1), np.clip(u, 0, w-1)], valid, restore


def peaks(uv, weights, radius=WINDOW):
    """Disjoint vote sets. Center support on an actual vector, then use its weighted local mean."""
    dist = ((uv[:, :, None] - uv[:, None])**2).sum(axis=-1)
    neighbors = dist <= radius*radius
    total = weights.sum(axis=1)
    require(np.all(total > 0), 'empty window')
    available = weights > 0
    for _ in range(PEAKS):
        counts = (neighbors & available[:, None]).sum(axis=-1)
        mass = (neighbors * (weights * available)[:, None]).sum(axis=-1)
        # Prefer stronger support then the larger population on exact ties.
        strongest = np.where(available, mass, -1).max(axis=1)
        pick = np.argmax((available & (mass == strongest[:, None])) * counts, axis=1)
        selected = available & neighbors[np.arange(len(uv)), pick]
        power = weights*selected
        amount = power.sum(axis=1)
        vector = (uv * power[..., None]).sum(axis=1) / np.where(amount > 0, amount, 1)[:, None]
        yield vector, selected.sum(axis=1), amount/total
        available &= ~selected


def frame_peaks(uv, weights):
    """Frame-wide peaks use integer-pixel votes and a unit-radius cross-shaped kernel."""
    rounded = np.rint(uv).astype('i4')
    cells, assign = np.unique(rounded, axis=0, return_inverse=True)
    assign = assign.ravel()
    index = {tuple(v): i for i, v in enumerate(cells)}
    # Do not allocate a dense velocity space. Only occupied bins can win.
    offsets = ((0, 0), (-1, 0), (1, 0), (0, -1), (0, 1))
    around = np.asarray([[index.get((x+i, y+j), len(cells)) for i, j in offsets] for x, y in cells])
    active = np.ones(len(uv), bool)
    for _ in range(PEAKS):
        mass = np.bincount(assign, weights=weights*active, minlength=len(cells)+1)
        grouped = mass[around].sum(axis=1)
        pick = np.argmax(np.where(mass[:-1] > 0, grouped, -1))
        selected = np.isin(assign, around[pick]) & active
        weight = weights[selected]
        share = weight.sum()/weights.sum()
        mean = (uv[selected]*weight[:, None]).sum(axis=0) / (weight.sum() if len(weight) else 1)
        yield mean[None], np.asarray([len(weight)]), np.asarray([share])
        active &= ~selected


def count(table, label, keys, real, chosen, modes, restore):
    selected = ((real-chosen)**2).sum(axis=1)
    best = np.full(len(real), np.inf, 'f4')
    reinforced = np.full(len(real), np.inf, 'f4')
    for rank, (centers, counts, mass) in enumerate(modes, 1):
        direction, n, fraction = centers[restore], counts[restore], mass[restore]
        error = ((real-direction)**2).sum(axis=1)
        error[n == 0] = np.inf
        now = np.minimum(best, error)
        reinforced = np.minimum(reinforced, np.where(n >= 2, error, np.inf))
        for radius in LEVELS:
            hit, original = now <= radius**2, selected <= radius**2
            fresh = hit & (best > radius**2)
            stats = (None, hit, fresh, reinforced <= radius**2, fraction * fresh, original,
                     hit & ~original, original & ~hit)
            row = table[(*label, rank, radius)]
            for j, v in enumerate(stats):
                row[:, j] += np.bincount(keys, weights=v, minlength=24)
        best = now


def score(inputs):
    table = defaultdict(lambda: np.zeros((24, 8)))
    for _, _, keys, real, chosen, bx, by, tiles in samples(*inputs):
        for index, stage in ((0, 'smooth'), (3, 'fine')):
            raw = tiles[index].astype('f4')
            local, valid, back = neighborhoods(bx, by, raw)
            world = raw.reshape(-1, 4)
            for method in ('uniform', 'confidence'):
                weights = valid.astype('f4')
                global_weight = np.ones(len(world), 'f4')
                if method == 'confidence':
                    weights *= confidence(local, stage)
                    global_weight *= confidence(world, stage)
                for axis, selection in (('xy', slice(0, 2)), ('x', slice(0, 1)), ('y', slice(1, 2))):
                    count(table, (stage, 'local', method, axis), keys, real[:, selection], chosen[:, selection],
                          peaks(local[..., selection], weights), back)
                count(table, (stage, 'frame', method, 'xy'), keys, real, chosen,
                      frame_peaks(world[:, :2], global_weight), np.zeros(len(keys), 'i4'))
    for key, cells in sorted(table.items()):
        for tag, values in sorted(reduce_bins(cells).items()):
            if tag not in ('all', 'interior-bright', 'interior-dark', 'added', 'removed'):
                continue
            n, hits, gained, backed, _, selected, rescued, lost = map(int, values)
            require(selected + rescued - lost == hits and 0 <= gained <= hits <= n and
                    0 <= backed <= hits, 'bad mode accounting')
            yield [tag, *key, n, hits, hits/n, gained, backed, values[4]/gained if gained else None,
                   selected, rescued, lost]


def main(a):
    with assessment(a) as (info, inputs, _, _):
        rows = list(score(inputs))
    table = a.output / 'modes.csv'
    write_table(table, HEADER, rows)
    info.update(modes_sha256=digest(table), driver_sha256=digest(HERE / 'wire_modes.py'), radius=WINDOW)
    with (a.output / 'modes.json').open('x') as out:
        json.dump(info, out, indent=2, sort_keys=True)
        out.write('\n')


if __name__ == '__main__':
    main(cli())
