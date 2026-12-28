#!/usr/bin/env python3
"""Paired pre-lock placement tests with genuine, absent and mistimed projection shifts."""
from argparse import ArgumentParser
from dataclasses import replace
import json
import os
from pathlib import Path
import subprocess
import tempfile
from types import SimpleNamespace

from build import HERE, digest
from clips import Clip, load_build, require, run_zero, verify_image
from measure import measure, summarize
from path_check import ARCHIVE, CORE, verify_sources
from post_mode import usage
from run import check_reference, cuts, numeric_bias, save, timeline
from summarize import FIELDS, write_table
from transitions import by_frame

DEFAULT = (*CORE, 'station-still', 'station-turn', 'station-brake', 'station-cut', 'station-walk')
NEGATIVE = ('station-pan', 'station-still', 'station-turn')
WINDOWS = ((0, 1), (1, 4), (4, 7), (0, 7), (7, 12), (0, 12), (12, 24), (0, 24))


def verify_pair(off, on):
    require(not off['recenter_option'] and on['recenter_option'], 'wrong placement arms')
    for k in ('provider', 'grid', 'sharp', 'temporal', 'verdict', 'locked_total', 'voted'):
        require(on[k] == off[k], 'changed temporal decisions ' + k)
    locks = off['locked_total']
    return [x-y for x, y in zip(locks, [0, *locks[:-1]], strict=True)]


def render(a, path, clip, reference):
    path.mkdir()
    clip.write(path)
    cmd = [a.bin / 'station', path, a.camera, str(a.seed), a.hud,
           str(0. if reference else numeric_bias(a.bias, clip)), str(int(reference)),
           str(a.spp if reference else 4), a.effect, str(int(reference))]
    result = subprocess.run(cmd, text=True, stderr=subprocess.PIPE, check=True)
    require(result.stderr.startswith('Station GL '), 'missing GPU renderer')
    return result.stderr.strip()


def shifted(clip, kind):
    if kind == 'centered':
        return replace(clip, pattern='off')
    if kind == 'late':
        # Picture carries the preceding phase despite the current label.
        return replace(clip, first=3)
    require(kind == 'matched', 'unexpected label condition')
    return clip


def describe(scores, locks, changed):
    for start, end in WINDOWS:
        yield f'{start}-{end-1}', end-start, sum(locks[start:end]), sum(changed[start:end]), \
            summarize(scores[start:end])


def display(a, folder, clip):
    image = folder / 'out.rgba'
    if a.hud == 'post':
        post = folder / 'out-hud.rgba'
        subprocess.run([a.bin / 'station', 'overlay', image, post,
                        *map(str, a.display), str(a.frames)], check=True)
        image.unlink()
        image = post
    verify_image(image, clip)
    return image


def study_case(a, name, sample, kind, ref, rows, renderer):
    clip, = timeline(a, 'rgss')
    inputs = shifted(clip, kind)
    require(clip.frames == 24 and clip.first == 0, 'requires a complete four-phase clip')
    with tempfile.TemporaryDirectory() as scratch:
        root = Path(scratch)
        raw, source = root / 'raw', root / 'input'
        require(render(a, raw, inputs, False) == renderer, 'different renderer')
        files = inputs.inspect(raw)
        if kind == 'late':
            require(files['in.rgba'] != sample['sources']['rgss'][0]['files']['in.rgba'],
                    'phase-shifted input did not change')
        else:
            require(files == sample['sources'][inputs.pattern][0]['files'], 'different public input')
        source.mkdir()
        clip.write(source)
        (raw / 'in.rgba').replace(source / 'in.rgba')
        ledger = digest(source / 'ledger.txt')
        require(ledger == sample['sources']['rgss'][0]['files']['ledger.txt'], 'different RGSS ledger')
        traces, frames, scores = {}, {}, {}
        for k in ('off', 'on'):
            out = root / k
            info = run_zero(a.bin, clip, source, out, True, recenter=k == 'on')
            count = usage(out / 'stderr.txt', a.post_motion, clip.frames)
            if a.post_motion:
                info['post_motion_sources'] = count
            image = display(a, out, clip)
            frames[k] = by_frame(image, a.frames)
            log = a.output / f'{name}-{kind}-{k}.jsonl'
            measure(a.bin / 'metrics', ref, image, clip, 12, log, cuts(a))
            scores[k] = [json.loads(line) for line in log.read_text().splitlines()]
            traces[k] = {**info, 'statistics': digest(log), 'display': digest(image)}
            image.unlink()
        require(digest(source / 'ledger.txt') == ledger and digest(source / 'in.rgba') == files['in.rgba'],
                'changed input or ledger')
        locks = verify_pair(traces['off'], traces['on'])
        require(traces['off'].get('post_motion_sources') == traces['on'].get('post_motion_sources'),
                'different enhanced source count')
        changed = [x != y for x, y in zip(frames['off'], frames['on'], strict=True)]
        require(not any(x and y for x, y in zip(locks, changed)), 'a locked output changed')
        for k in ('off', 'on'):
            for window, count, locked, delta, s in describe(scores[k], locks, changed):
                classes = s['classes']
                rows.append([name, kind, k, window, count, locked, delta, *(s[f] for f in FIELDS),
                             *(classes.get(f, {}).get('mae') for f in ('opaque', 'wire', 'hud'))])
        print(name, kind, 'changes', sum(changed), 'locks', sum(locks),
              'early PSNR', *(round(summarize(scores[k][:7])['psnr'], 3) for k in ('off', 'on')),
              flush=True)
        return {'inputs': files, 'ledger': ledger, 'arms': traces, 'frames': frames}


def main(args):
    archive = ARCHIVE / 'provenance.json'
    old = json.loads(archive.read_text())
    cases = old['captures']
    build = load_build(args.bin)
    require('recenter' in build.get('zero_options', []), 'needs the guarded placement option')
    args.output.mkdir(mode=0o700)
    records = []
    data = {'complete': False, 'build': build, 'cases': {}, 'targets': {}, 'station': digest(archive),
            'drivers': {k: digest(HERE / k) for k in
                        ('preview.py', 'measure.py', 'transitions.py', 'run.py', 'clips.py')}}
    receipt = args.output / 'report.json'
    save(receipt, data)
    selected = tuple(dict.fromkeys((*DEFAULT, *cases))) if args.all else DEFAULT
    for name in (NEGATIVE if args.probes else selected):
        sample = cases[name]
        verify_sources(build, old['builds'][sample['zero']])
        a = SimpleNamespace(**sample['settings'], bin=args.bin, output=args.output, post_motion=args.post_motion)
        data['cases'][name] = {}
        with tempfile.TemporaryDirectory(dir=args.reference_temp) as temp:
            ref = Path(temp) / 'ref'
            target = Clip(*a.display, *a.display, a.frames, a.fps, 'off')
            renderer = render(a, ref, target, True)
            require(check_reference(ref, a.frames * target.ow * target.oh) == sample['reference'],
                    'different target')
            data['targets'][name] = renderer
            for kind in (('matched', 'centered', 'late') if name in NEGATIVE else ('matched',)):
                data['cases'][name][kind] = study_case(a, name, sample, kind, ref, records, renderer)
                save(receipt, data)
    require(load_build(args.bin) == build, 'changed build')
    table = args.output / 'quality.csv'
    write_table(table, ['case', 'input', 'recenter', 'window', 'frames', 'locks', 'changes', *FIELDS,
                        'opaque_mae', 'wire_mae', 'hud_mae'], records)
    data['table'] = digest(table)
    data['complete'] = True
    save(receipt, data)


if __name__ == '__main__':
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('bin', type=Path)
    parser.add_argument('output', type=Path)
    group = parser.add_mutually_exclusive_group()
    group.add_argument('--all', action='store_true')
    group.add_argument('--probes', action='store_true', help='three matched cases and six negative controls')
    parser.add_argument('--post-motion', action='store_true', help='require enhanced temporal workers')
    parser.add_argument('--reference-temp', type=Path)
    opts = parser.parse_args()
    os.umask(0o077)
    main(opts)
