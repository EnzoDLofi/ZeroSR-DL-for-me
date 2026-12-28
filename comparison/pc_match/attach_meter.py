#!/usr/bin/env python3
"""Check a later balanced meter against an untimed qualification without rewriting either."""
from argparse import ArgumentParser
from pathlib import Path

from build import HERE, digest
from clips import require
from paired_meter import ORDER, audit
from path_check import ARCHIVE
from post_mode import usage
from qualification_report import load, verify


def match(meter, *, adapters, archive, sample, trial):
    image = archive['captures']['station-pan']['results']
    workers = {k: adapters['build'][k] for k in ('zero', 'dlss', 'fsr4')}
    require(meter['workers'] == dict(workers, trial=trial), 'different scaler binary')
    require(meter['runtime'] == {k: adapters['providers'][k]['binary'] for k in ('dlss', 'fsr4')},
            'different provider')
    require(meter['images'] == dict(baseline=image['zero-accum'], trial=sample['display'],
                                    dlss=image['dlss-rgss'], fsr4=image['fsr4-rgss']),
            'different camera results')
    require(meter['drivers'] == {k: digest(HERE/k) for k in
                                 ('paired_meter.py', 'host_meter.py', 'clips.py')},
            'different timing implementation')


def attach(root, proof, results, expected):
    verify(root, proof)
    state = load(root/'checks.json')
    require(state.get('timing_omitted') is True, 'qualification already includes timing')
    timing = results/'timing.json'
    require(digest(timing) == expected, 'different timing record')
    audit(results)
    meter = load(timing)
    case = root/'station/report.json'
    archive = ARCHIVE/'provenance.json'
    require(meter['trial'] == digest(case) and meter['station'] == digest(archive),
            'different public qualification or station')
    sample = load(case)['cases']['station-pan']['zero-accum']
    match(meter, adapters=load(HERE/'evidence/transitions/provenance.json'),
          archive=load(archive), sample=sample, trial=state['candidate']['workers']['zero'])
    for i in range(len(ORDER)):
        actual = usage(results/f'{i}-trial/stderr.txt', state['post_motion'], 24)
        require(actual == state['station']['station-pan']['enhanced'],
                'different enhanced frame count')
    print('Verified independent meter', expected)
    print('microseconds, opening 0–6 median, settled 12–23 median, p95, max')
    for arm, windows in meter['dispatch_us'].items():
        print(arm, windows['probe']['median'], *(windows['late'][k] for k in ('median', 'p95', 'max')))
    print('Vendor repeats with measured drift', sum('drift' in r for r in meter['runs']))


if __name__ == '__main__':
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('qualification', type=Path)
    parser.add_argument('proof')
    parser.add_argument('timing', type=Path)
    parser.add_argument('expected')
    args = parser.parse_args()
    attach(args.qualification, args.proof, args.timing, args.expected)
