"""Retain disjoint wire regions without copying the high-cardinality instance tables."""
import argparse
import csv
import json
import math
from collections import Counter, defaultdict
from pathlib import Path

from build import digest
from clips import require
from summarize import write_table

COUNTS = ('pixels', 'tracked', 'severe', 'over16')
HEADER = ('input', 'arm', 'region', 'geometry', *COUNTS, 'temporal2', 'flicker')


def region(scene, site):
    if scene == 'station':
        return {9: 'overhead', 13: 'rail', 14: 'skyline'}[site]
    # The last 90 meshes in Mill.layout, numbered from one by Mill.instance.
    require(scene == 'turbine' and 0 < site <= 556 and site != 507, 'unknown fixture')
    if site < 467:
        return 'other'
    if site <= 506:
        return 'grating'
    if site <= 516:
        return 'vertical-strips'
    if site <= 552:
        return 'guard'
    return 'diagonals'


def cells(path):
    with path.open() as file:
        for row in csv.DictReader(file):
            if row['target'] == 'all':
                yield row


def groups(sites, bins):
    receipt = json.loads((sites / 'wire.json').read_text())
    manifest = bins / 'receipt.json'
    require(digest(manifest) == receipt['bins_sha256'], 'wrong source histogram')
    scene = json.loads(manifest.read_text())['scene']
    for name in ('instances', 'edges'):
        require(digest(sites / (name + '.csv')) == receipt[name + '_sha256'], 'wrong ' + name)
    totals = defaultdict(Counter)
    each = defaultdict(Counter)
    for row in cells(sites / 'instances.csv'):
        key = row['input'], row['arm'], row['geometry']
        counts = {k: int(row[k]) for k in COUNTS}
        counts['temporal2'] = float(row['temporal2'])
        totals[key].update(counts)
        each[key + (region(scene, int(row['site'])),)].update(counts)
    for row in cells(sites / 'edges.csv'):
        actual = totals.pop((row['input'], row['arm'], row['geometry']))
        require(all(actual[k] == int(row[k]) for k in COUNTS), 'inconsistent region populations')
        require(math.isclose(actual['temporal2'], float(row['temporal2']), rel_tol=1e-6),
                'inconsistent region error')
    require(not totals, 'extra region')
    for (size, arm, geometry, label), values in sorted(each.items()):
        n, energy = values['tracked'], values['temporal2']
        yield [size, arm, label, geometry, *(values[k] for k in COUNTS), energy,
               math.sqrt(energy/n) if n else None]


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for field in ('sites', 'bins', 'output'):
        parser.add_argument(field, type=Path)
    args = parser.parse_args()
    write_table(args.output, HEADER, list(groups(args.sites, args.bins)))
