#!/usr/bin/env python3
"""Check guarded placement across slow and fast changes on the same indexed RGSS inputs."""
from argparse import ArgumentParser
import json
import os
from pathlib import Path
import tempfile

from build import HERE, digest
from clips import Clip, load_build, require
from measure import measure, summarize
from path_check import verify_sources
from preview import verify_pair
from run import check_reference, save
from summarize import FIELDS, write_table
from transition_summary import audit, windows
from transition_workers import pack, zero
from transitions import DISPLAY, SCHEDULES, by_frame, labels, render


def indexed(a, previous, tag, slots, work, extra):
    clips = labels('drs', 'rgss')
    outputs, arms = {}, {}
    # Materialize sources one at a time. Discard per-pixel engine data
    # before creating the input ring or starting either compositor.
    with tempfile.TemporaryDirectory(dir=work) as scratch:
        root = Path(scratch)
        sources = []
        for c, expected in zip(clips, previous['sources']['rgss'], strict=True):
            path = root / str(c.iw)
            path.mkdir()
            gpu = render(a.bin / 'station', path, c)
            require(gpu == previous['renderer'] and c.inspect(path) == expected['files'],
                    'different camera or input')
            for item in ('depth.r32f', 'motion.rg16f', 'reactive.r8'):
                (path / item).unlink()
            sources.append((c, path))
        ring = root / 'ring'
        pack(sources, ring)
        for _, path in sources:
            (path / 'in.rgba').unlink()
        prior = previous['arms'][tag]['trace']
        require(digest(ring / 'in.rgba') == prior['colors'], 'different indexed colors')
        for mode, folder in (('off', extra), ('on', work)):
            out = folder / mode
            info = zero(a.bin, clips, slots, ring, out, mode == 'on')
            require(info['ledger'] == prior['ledger'] and digest(ring / 'in.rgba') == prior['colors'],
                    'different schedule or changed input')
            (ring / 'ledger.txt').unlink()
            outputs[mode], arms[mode] = out / 'out.rgba', info
    return clips[0], outputs, arms


def paired(a, previous, name, slots, work, extra, table):
    tag = name + '-zero-rgss'
    clip, outputs, arms = indexed(a, previous, tag, slots, work, extra)
    locks = verify_pair(arms['off'], arms['on'])
    frames = {k: by_frame(image, clip.frames) for k, image in outputs.items()}
    changed = [x != y for x, y in zip(frames['off'], frames['on'], strict=True)]
    require(not any(x and y for x, y in zip(locks, changed)), 'a locked output changed')
    ref = work / 'reference'
    ref.mkdir()
    target = Clip(*DISPLAY, *DISPLAY, clip.frames, clip.fps, 'off')
    renderer = render(a.bin / 'station', ref, target, reference=256)
    require(renderer == previous['renderer'] and
            check_reference(ref, clip.ow*clip.oh*clip.frames) == previous['reference'],
            'different camera or target')
    results = {}
    for mode, image in outputs.items():
        log = a.output / f'{name}-{mode}.jsonl'
        result = measure(a.bin / 'metrics', ref, image, clip, 12, log)
        arms[mode]['statistics'] = digest(log)
        scores = [json.loads(line) for line in log.read_text().splitlines()]
        for window, group in [*windows('drs', tag), ('0-6', range(7)), ('7-11', range(7, 12))]:
            s = summarize([scores[i] for i in group])
            table.append([name, mode, window, len(group), sum(locks[i] for i in group),
                          sum(changed[i] for i in group), *(s[f] for f in FIELDS)])
        results[mode] = round(result['whole']['psnr'], 4)
    print(name, 'changes', sum(changed), 'locks', sum(locks), 'PSNR', results, flush=True)
    return {'arms': arms, 'frames': frames, 'schedule': slots}


def main(a):
    data, sha = audit('drs', a.previous)
    published = HERE / 'evidence/transitions/provenance.json'
    require(sha == json.loads(published.read_text())['reports']['drs'], 'different public DRS report')
    build = load_build(a.bin)
    verify_sources(build, data['build'])
    require('recenter' in build.get('zero_options', []), 'needs the guarded placement option')
    a.output.mkdir(mode=0o700)
    report = {'complete': False, 'source': sha, 'build': build, 'cases': {},
              'drivers': {n: digest(HERE / n) for n in ('preview_drs.py', 'preview.py',
                          'transition_workers.py', 'transitions.py', 'measure.py', 'clips.py')}}
    receipt = a.output / 'report.json'
    save(receipt, report)
    rows = []
    for name in ('fast', 'hold'):
        with tempfile.TemporaryDirectory() as work, tempfile.TemporaryDirectory(dir=a.arm_temp) as extra:
            report['cases'][name] = paired(a, data, name, SCHEDULES[name], Path(work), Path(extra), rows)
        save(receipt, report)
    require(load_build(a.bin) == build and digest(a.previous / 'report.json') == sha, 'changed evidence')
    table = a.output / 'quality.csv'
    write_table(table, ['case', 'recenter', 'window', 'frames', 'locks', 'changes', *FIELDS], rows)
    report['table'] = digest(table)
    report['complete'] = True
    save(receipt, report)


if __name__ == '__main__':
    parser = ArgumentParser(description=__doc__)
    for field in ('bin', 'previous', 'output'):
        parser.add_argument(field, type=Path)
    parser.add_argument('--arm-temp', type=Path, help='alternate scratch volume for the first image')
    args = parser.parse_args()
    os.umask(0o077)
    main(args)
