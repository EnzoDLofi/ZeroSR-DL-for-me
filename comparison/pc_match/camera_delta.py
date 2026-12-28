#!/usr/bin/env python3
"""Paired changes by camera path. Keep variants of the Station pan together."""
import argparse
from functools import lru_cache
from itertools import combinations_with_replacement
import math
from pathlib import Path

import numpy as np

from clips import require
from station import CASES, CONTROLS, PRIMARY
from trial_delta import FIELDS, REFERENCES, compare, load

TURBINE = ('turbine-still', 'turbine-pan', 'turbine-walk')
CAMERAS = (*PRIMARY, *TURBINE)


@lru_cache(maxsize=3)
def weights(n):
    """Each unique count vector, weighted by how many of n**n draws produce it."""
    require(2 <= n <= 9, 'unsupported camera count')
    counts, multiplicity = [], []
    for draw in combinations_with_replacement(range(n), n):
        row = [draw.count(k) for k in range(n)]
        mult = math.factorial(n) // math.prod(math.factorial(k) for k in row)
        counts.append(row)
        multiplicity.append(mult)
    require(sum(multiplicity) == n ** n, 'missing camera draws')
    return np.array(counts, dtype=np.float64), np.array(multiplicity, dtype=np.int64)


def interval(values):
    """Same linear order-statistic interpolation as summarize.ci6, without n**n storage."""
    values = np.asarray(values, dtype=np.float64)
    n = len(values)
    require(values.ndim == 2 and values.shape[1] and np.isfinite(values).all(), 'invalid values')
    counts, mult = weights(n)
    distribution = np.einsum('ik,kj->ij', counts, values)/n
    result = []
    for series in distribution.T:
        order = series.argsort()
        mass = mult[order].cumsum()
        bounds = []
        for num in (1, 39):
            i, part = divmod((n**n-1)*num, 40)
            a, b = series[order[mass.searchsorted([i, i+1], side='right')]]
            bounds.append(a + (b-a)*part/40)
        result.append(bounds)
    return np.array(result)


def paths(data, group_pan):
    require(data.keys() == set(CASES) | set(TURBINE), 'wrong camera list')
    require(len(CAMERAS) == 9 and len(CONTROLS) == 14 and
            all(CASES[k].camera == 'pan' for k in CONTROLS), 'unexpected pan study')
    raw = {k: np.array(v, dtype=np.float64) for k, v in data.items()}
    require(all(v.shape == (len(FIELDS),) and np.isfinite(v).all() for v in raw.values()),
            'invalid camera metrics')
    values = np.stack([raw[k] for k in CAMERAS])
    if group_pan:
        values[CAMERAS.index('station-pan')] = np.mean(
            [raw[k] for k in ('station-pan', *CONTROLS)], axis=0)
    return values


def studies(base, trial, peer=None):
    delta = compare(base, trial)
    index, names, table = load(trial)
    require('scores.json' in index['assets'], 'need unrounded trial and common baseline')
    out = {'base': delta}
    if peer is not None:
        left = compare(base, peer)
        other = load(peer)[0]
        require('scores.json' in other['assets'] and other['fixed'] != index['fixed'],
                'need a distinct measured peer')
        out['peer'] = {k: tuple(y-x for x, y in zip(left[k], delta[k], strict=True)) for k in names}
    for ref in REFERENCES:
        out[ref] = {k: table[k, ref] for k in names}
    return out


def summarize(values):
    lo, hi = interval(values).T
    gains = values < 0
    gains[:, 0] = values[:, 0] > 0
    return zip(FIELDS, values.mean(axis=0), lo, hi, gains.sum(axis=0), strict=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('base', type=Path)
    parser.add_argument('trial', type=Path)
    parser.add_argument('--peer', type=Path)
    args = parser.parse_args()
    print('study,against,metric,mean,lower,upper,better,total')
    for reference, rows in studies(args.base, args.trial, args.peer).items():
        for group_pan in (False, True):
            study = 'pan-variants-together' if group_pan else 'primary'
            values = paths(rows, group_pan)
            for metric, avg, low, high, better in summarize(values):
                print(f'{study},{reference},{metric},{avg:.8f},{low:.8f},{high:.8f},{better},{len(values)}')
