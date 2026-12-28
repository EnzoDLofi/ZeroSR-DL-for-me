#!/usr/bin/env python3
"""Identify luma error repeating across the same four input phases on complete surface tracks."""
from argparse import ArgumentParser
from contextlib import ExitStack
import csv
import io
import json
import math
from pathlib import Path
import subprocess
import tempfile

import numpy as np

from build import HERE, digest
from clips import load_build, require
from measure import CLASSES
from streams import checked

REFERENCES = ('truth.rgba', 'flow.bin', 'id.bin', 'instance.u32', 'coverage.r8')
ARMS = ('zero-accum', 'dlss-rgss', 'fsr4-rgss')
EXTRA = ('zero-center', 'zero-current', 'native')
HEADER = ['arm', 'group', 'tracks', 'endpoint_pixels', 'fraction', 'ac_rms', 'fps4_rms',
          'fps2_rms', 'other_rms', 'lag1_rms', 'lag4_rms', 'period4_rms', 'period4_fraction',
          'cross_cycle_codes2', 'recurring_ppm', 'contrast', 'gain']
POWER = ('variance', 'fundamental', 'alternating', 'residual', 'lag1', 'lag4')


def measure(program, folder, image, w, h, gain=1., expected=None):
    cmd = [program, folder, image, str(w), str(h)]
    if expected is not None:
        cmd += [str(gain), str(expected)]
    data = subprocess.check_output(cmd, text=True)
    rows = {}
    for line in csv.DictReader(io.StringIO(data)):
        group = line.pop('group')
        vals = {key: float(value) for key, value in line.items()}
        n = vals['tracks']
        require(group not in rows and n.is_integer() and 0 <= vals['recurring'] <= n <= w*h
                and all(math.isfinite(x) for x in vals.values()) and min(vals[k] for k in POWER) >= 0,
                'invalid cycle statistics')
        require(math.isclose(vals['variance'], vals['fundamental'] + vals['alternating'] + vals['residual'],
                             rel_tol=2e-8, abs_tol=1e-6), 'inconsistent phase decomposition')
        rows[group] = vals
    for partition in (CLASSES[:-1], ('same_footprint', 'mixed_footprint'), ('touched_hud', 'no_hud')):
        require(sum(rows[g]['tracks'] for g in partition) == rows['all']['tracks'], 'missing tracks')
    return rows


def scores(values):
    n = int(values['tracks'])
    if not n:
        return [None] * 10
    period = values['fundamental'] + values['alternating']
    return [math.sqrt(values[k]/n) for k in POWER] + [
        math.sqrt(period/n), period/values['variance'] if values['variance'] > 1e-10*n else None,
        values['cross']/n, 1e6*values['recurring']/n]


def analyze(program, folder, image, w, h, label, settled, matched):
    last = np.memmap(folder / 'id.bin', 'u1', mode='r', offset=w*h*23, shape=(w*h,))
    final = dict(zip(CLASSES[:-1], np.bincount(last, minlength=8), strict=True))
    final['all'] = w*h
    contrasts = [('raw', 1., settled['luma_rmse'])]
    if matched:
        require(settled['match_gain'] is not None and settled['matched_luma_rmse'] is not None,
                'undefined matched contrast')
        contrasts.append(('matched', settled['match_gain'], settled['matched_luma_rmse']))
    counts, table = {}, []
    for mode, gain, expected in contrasts:
        rows = measure(program, folder, image, w, h, gain, expected)
        for group, values in rows.items():
            n = int(values['tracks'])
            require(counts.setdefault(group, n) == n, 'different tracks across contrast tests')
            total = int(final.get(group, w*h))
            table.append([label, group, n, total, n/total if total else None, *scores(values), mode, gain])
    return table


def verify_phase_build(path):
    build = load_build(path)
    require('phase' in build['bin_sha256'] and
            build['source_sha256']['phase']['phase.cpp'] == digest(HERE / 'phase.cpp'),
            'rebuild the phase diagnostic with build.py --phase')
    return build


def verified_report(capture):
    source = capture / 'report.json'
    data = json.loads(source.read_text())
    setup = data['settings']
    require(data['complete'] and setup['frames'] == 24 and setup['warm'] == 12 and
            setup['fps'] == 30 and not setup['resize'], 'expected complete 24-frame comparison at 30 Hz')
    entry, = data['sources']['rgss']
    require(entry['clip']['first'] == 0 and entry['clip']['resets'] in ([0], [0, 12]),
            'cycle interval crosses a reset')
    return data, digest(source)


def run(args):
    base, sha = verified_report(args.capture)
    w, h = base['settings']['display']
    require(len(args.arms) == len(set(args.arms)), 'duplicate arm')
    from summarize import write_table
    build = verify_phase_build(args.bin)
    targets = [(arm, args.capture, base, arm) for arm in args.arms]
    audit = dict(build=build, driver=digest(HERE / 'phase.py'), report_sha256=sha, images={})
    if args.candidate:
        other, other_sha = verified_report(args.candidate)
        require(other['previous_report_sha256'] == sha and other['settings'] == base['settings'] and
                other['sources']['rgss'] == base['sources']['rgss'] and other['reference'] == base['reference'],
                'candidate does not match retained capture')
        targets.append(('candidate', args.candidate, other, 'zero-accum'))
        audit['candidate_sha256'] = other_sha
    args.output.mkdir(mode=0o700)
    table = []
    counts = {}
    reference = args.references
    with tempfile.TemporaryDirectory(dir=args.output) as temp, ExitStack() as handles:
        folder = Path(temp)
        for name in REFERENCES:
            handles.enter_context(checked(reference / name, folder / name, base['reference'][name]))
        for label, source, capture, arm in targets:
            item = capture['results'][arm]
            filename = arm + '.rgba'
            image_hash = audit['images'][label] = item['sha256']
            print('Measuring', label, flush=True)
            with checked(source / filename, folder / (label + '.rgba'), image_hash,
                         item.get('packed_sha256')) as image:
                rows = analyze(args.bin / 'phase', folder, image, w, h, label, item['settled'], args.matched)
            for row in rows:
                require(counts.setdefault(row[1], row[2]) == row[2], 'different track denominators')
                table.append(row)
    write_table(args.output / 'cycles.csv', HEADER, table)
    audit['table_sha256'] = digest(args.output / 'cycles.csv')
    (args.output / 'phase.json').write_text(json.dumps(audit, indent=2, sort_keys=True) + '\n')


if __name__ == '__main__':
    p = ArgumentParser(description=__doc__)
    p.add_argument('bin', type=Path)
    p.add_argument('capture', type=Path)
    p.add_argument('references', type=Path, help='station cache case, Cycles reference dir or raw witnesses')
    p.add_argument('output', type=Path)
    p.add_argument('--arms', choices=ARMS + EXTRA, nargs='+', default=ARMS)
    p.add_argument('--candidate', type=Path, help='matching retained Zero-only replay')
    p.add_argument('--matched', action='store_true', help='also test the normalized contrast control')
    run(p.parse_args())
