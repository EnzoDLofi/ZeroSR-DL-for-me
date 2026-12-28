#!/usr/bin/env python3
"""Compare fixed and alternating input-image paths against published station cases."""
from argparse import ArgumentParser
import csv
from dataclasses import replace
import json
import os
from pathlib import Path
import subprocess
import tempfile
from types import SimpleNamespace

from build import HERE, digest
from clips import require, verify_image
from measure import measure
import phase
from post_mode import usage
from run import check_reference, cuts, render, replay, save, segment, timeline
from summarize import FIELDS, write_table
from transition_workers import pack, zero

ARCHIVE = HERE / 'evidence/station'
CORE = ('station-pan', 'pan-soft', 'pan-taa', 'pan-grain')
ARMS = {'off': ('zero-center',), 'rgss': ('zero-current', 'zero-accum')}
COMPARE = ('provider', 'grid', 'sharp', 'temporal', 'recenter_option', 'verdict',
           'locked_total', 'voted', 'rgba_sha256')


def verify_sources(build, original):
    current = build['source_sha256']
    pair = current['zero-drs'].copy()
    pair.pop('live_replay.h')
    require(current['zero'] and current['zero'] == pair, 'unpaired worker sources')
    for name in ('station', 'metrics', 'recenter'):
        require(build['bin_sha256'][name] == original['bin_sha256'][name], 'different ' + name)


def same_result(a, b):
    for key in COMPARE:
        require(a[key] == b[key], 'different indexed result for ' + key)


def check_controls(cases):
    base = cases['station-pan']
    for name, kind in zip(CORE, ('base', 'soft', 'taa', 'grain'), strict=True):
        row = cases[name]
        require(row['settings'] == {**base['settings'], 'effect': kind}
                and row['reference'] == base['reference'], 'different upstream target')
    for p in ARMS:
        inputs = [cases[name]['sources'][p][0]['files'] for name in CORE]
        require(len({v['in.rgba'] for v in inputs}) == len(CORE), 'unvaried upstream control')
        for k in ('source.txt', 'ledger.txt', 'depth.r32f', 'motion.rg16f'):
            require(len({v[k] for v in inputs}) == 1, 'different camera controls ' + k)


def linked(a, clip, source, work):
    # The same timestamped camera roll fills two independent Vulkan
    # image slots. Alternate images without changing the active extent.
    # The compositor gets offsets only, including at the unannounced cut.
    pack([(clip, source)] * 2, work / 'ring')
    fixed = replace(clip, resets=(0,))
    slots = [i % 2 for i in range(clip.frames)]
    return zero(a.bin, [fixed] * 2, slots, work / 'ring', work / 'indexed', a.recenter)


def target(a, clip, path, expected):
    if not path.exists():
        path.mkdir()
        render(a, clip, path, True)
        for name in ('in.rgba', 'depth.r32f', 'motion.rg16f', 'reactive.r8'):
            (path / name).unlink()
        require(check_reference(path, clip.ow * clip.oh * clip.frames) == expected, 'different target')


def run_case(args, case, sample, baseline, original, root):
    require(sample['zero_settings'] == dict(grid='any', recenter_option=False, sharp=0.),
            'unknown published Zero settings')
    a = SimpleNamespace(**sample['settings'], bin=args.bin, recenter=args.recenter, sharp=0., grid='any')
    records, cycles, details = [], [], {}
    for sequence, arms in ARMS.items():
        clip, = timeline(a, sequence)
        with tempfile.TemporaryDirectory(dir=root) as scratch:
            work = Path(scratch)
            raw, source = work / 'raw', work / 'source'
            raw.mkdir()
            bias = render(a, clip, raw, False)
            files = segment(raw, source, clip, a.frames)
            expected, = sample['sources'][sequence]
            require(files == expected['files'] and bias == expected['lod'], 'different source ' + case)
            for item in ('depth.r32f', 'motion.rg16f', 'reactive.r8'):
                (source / item).unlink()
            for name in arms:
                image, static = replay(a, clip, source, work / name, name, None, 'all')
                temporal = name == 'zero-accum'
                count = usage(work / name / 'stderr.txt', args.post_motion, clip.frames, temporal=temporal)
                live = None
                if name != 'zero-current':
                    live = linked(a, clip, source, work)
                    same_result(static, live)
                    require(usage(work / 'indexed/stderr.txt', args.post_motion, clip.frames,
                                  temporal=temporal) == count,
                            'different enhanced source count')
                    (work / 'indexed/out.rgba').unlink()
                    (work / 'ring/in.rgba').unlink()
                if a.hud == 'post':
                    composed = image.with_name('with-hud.rgba')
                    subprocess.run([a.bin / 'station', 'overlay', image, composed,
                                    *map(str, a.display), str(a.frames)], check=True)
                    image = composed
                sha = verify_image(image, clip)
                match = sha == sample['results'][name]
                require(match or not original, 'archived Zero failed to reproduce ' + case + ' ' + name)
                metadata = {'fixed': static, 'indexed': live, 'display': sha, 'archived': match}
                if args.post_motion and temporal:
                    metadata['post_motion_sources'] = count
                if match and not args.rescore:
                    metrics = baseline[case, name]
                    origin = 'archive'
                else:
                    ref = root / 'target'
                    target(a, clip, ref, sample['reference'])
                    path = args.output / f'{case}-{name}.jsonl'
                    result = measure(a.bin / 'metrics', ref, image, clip, a.warm, path, cuts(a))
                    metrics = result['settled']
                    origin = 'fresh'
                    metadata['statistics'] = digest(path)
                    metadata['settled'] = metrics
                    if name == 'zero-accum':
                        phase_rows = phase.analyze(a.bin / 'phase', ref, image, *a.display, name,
                                                   metrics, True)
                        cycles.extend([[case, *row] for row in phase_rows])
                records.append([case, name, sha, int(match), int(live is not None),
                                static['locked_total'][-1], origin, *(metrics[k] for k in FIELDS)])
                details[name] = metadata
                print(case, name, 'archived' if match else 'changed', sha[:12], flush=True)
                image.unlink()
            for key in ('in.rgba', 'source.txt', 'ledger.txt'):
                require(digest(source / key) == files[key], 'source changed during replay')
    return records, cycles, details


def main(args):
    archive = ARCHIVE / 'provenance.json'
    old = json.loads(archive.read_text())
    cases = old['captures']
    check_controls(cases)
    build = phase.verify_phase_build(args.bin)
    with (ARCHIVE / 'quality.csv').open() as stream:
        baseline = {(r['case'], r['arm']): r for r in csv.DictReader(stream)}
    names = list(cases) if args.all else CORE
    args.output.mkdir(mode=0o700)
    table, cycles = [], []
    proof = {'complete': False, 'build': build, 'cases': {}, 'station': digest(archive),
             'quality': digest(ARCHIVE / 'quality.csv'),
             'drivers': {key: digest(HERE / key) for key in ('path_check.py', 'clips.py',
                         'run.py', 'transition_workers.py', 'phase.py', 'measure.py')}}
    receipt = args.output / 'report.json'
    save(receipt, proof)
    for name in names:
        case = cases[name]
        verify_sources(build, old['builds'][case['zero']])
        same = build['bin_sha256']['zero'] == case['zero'] and not args.recenter
        with tempfile.TemporaryDirectory() as scratch:
            rows, trace, metadata = run_case(args, name, case, baseline, same, Path(scratch))
        proof['cases'][name] = metadata
        save(receipt, proof)
        table.extend(rows)
        cycles.extend(trace)
    require(build == phase.verify_phase_build(args.bin), 'tools changed')
    output = args.output / 'quality.csv'
    write_table(output, ['case', 'arm', 'display', 'archived', 'indexed', 'locks',
                         'source', *FIELDS], table)
    proof['table'] = digest(output)
    if cycles:
        path = args.output / 'cycles.csv'
        write_table(path, ['case', *phase.HEADER], cycles)
        proof['cycles'] = digest(path)
    proof['complete'] = True
    save(receipt, proof)
    print('Verified', len(names), 'public cases with', 2*len(names), 'indexed comparisons')


if __name__ == '__main__':
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('bin', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--all', action='store_true', help='all station cases, including cuts and post HUD')
    parser.add_argument('--recenter', action='store_true')
    parser.add_argument('--post-motion', action='store_true', help='require enhanced temporal workers')
    parser.add_argument('--rescore', action='store_true', help='also remeasure exact archive matches')
    opts = parser.parse_args()
    os.umask(0o077)
    main(opts)
