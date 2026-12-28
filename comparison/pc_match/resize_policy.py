#!/usr/bin/env python3
"""Replay continuous GPU SR with the shipping layer's resize policy, then score against the fixed-camera arms."""
from argparse import ArgumentParser
from dataclasses import asdict, dataclass
import json
import os
from pathlib import Path
import shutil
import tempfile

from build import HERE, digest
from clips import Clip, load_build, require
from measure import measure, summarize
from post_mode import usage
from qualification_report import verify
from run import check_reference, save
from summarize import FIELDS, write_table
from transition_summary import windows
from transition_workers import pack, zero
from transitions import DISPLAY, SCHEDULES, by_frame, labels, render


def inactive(slots):
    """SPIR-V, RGSS4, step on present. No generation. One successful present per source."""
    first = delay = 0
    for i, slot in enumerate(slots):
        if i and slot != slots[i-1]:
            stay, first = i - first, i
            delay = 1 if not delay or stay >= 8 else max(stay, delay)
        if i - first < delay:
            yield i


@dataclass(frozen=True)
class Mixed(Clip):
    centered: tuple = ()

    def offset(self, frame):
        return (0., 0.) if frame in self.centered else super().offset(frame)


def switched(path, out, clip, files, selected):
    """Take a complete frame at the same timestamp and geometry from one of two verified renders."""
    stride = clip.iw * clip.ih * 4
    require(len(files) == 2 and all(len(x) == clip.frames for x in files), 'missing input hashes')
    with (path / 'rgss').open('rb') as on, (path / 'off').open('rb') as off, out.open('xb') as dest:
        for f in range(clip.frames):
            src = off if f in selected else on
            src.seek(f * stride)
            block = src.read(stride)
            require(len(block) == stride, 'short source image')
            dest.write(block)
    expected = [files[int(i in selected)][i] for i in range(clip.frames)]
    require(by_frame(out, clip.frames) == expected, 'different input image or camera time')
    return expected


def locks(trace, omitted, count):
    totals = trace['locked_total']
    delta = [b-a for a, b in zip([0] + totals[:-1], totals)]
    require(len(delta) == count and set(delta) <= {0, 1}, 'incoherent lock history')
    require(not any(delta[i] for i in omitted), 'inactive source contributed history')
    return delta


def sources(worker, work, original):
    for i in range(len(labels('drs', 'rgss'))):
        folder = work / str(i)
        folder.mkdir()
        for arm in ('off', 'rgss'):
            clip = labels('drs', arm)[i]
            with tempfile.TemporaryDirectory(dir=folder) as temp:
                path = Path(temp)
                require(render(worker, path, clip) == original['renderer'], 'changed renderer')
                item = original['sources'][arm][i]
                require(clip.inspect(path) == item['files'] and
                        by_frame(path/'in.rgba', clip.frames) == item['color_frames'],
                        'changed input controls')
                (path/'in.rgba').rename(folder/arm)


def inputs(work, ring, mixed, slots, original):
    omitted = tuple(inactive(slots))
    geometries = [Mixed(**asdict(c), centered=omitted) for c in labels('drs', 'rgss')]
    keep = []
    for i, clip in enumerate(geometries):
        path = mixed/str(i)
        path.mkdir()
        controls = [original['sources'][k][i]['color_frames'] for k in ('rgss', 'off')]
        hashes = switched(work/str(i), path/'in.rgba', clip, controls, omitted)
        keep.append((clip, path, hashes))
    pack([(c, path) for c, path, _ in keep], ring)
    return geometries, omitted, [keep[s][2][f] for f, s in enumerate(slots)]


def evaluate(root, original, bins, directory, name, report):
    slots = SCHEDULES[name]
    ref = root/'reference'
    with tempfile.TemporaryDirectory(dir=root) as scratch:
        temp = Path(scratch)
        ring = temp/'colors'
        clips, omitted, shown = inputs(root, ring, temp, slots, original)
        before = digest(ring/'in.rgba')
        out = temp/'output'
        trace = zero(bins, clips, slots, ring, out, False)
        require(before == digest(ring/'in.rgba'), 'worker changed its input')
        delta = locks(trace, omitted, len(slots))
        sources_used = usage(out/'stderr.txt', report['post_motion'], len(slots))
        require((sources_used or 0) <= sum(delta), 'more enhanced frames than locks')
        trace['colors'] = before
        log = directory/(name+'-policy.jsonl')
        measure(bins/'metrics', ref, out/'out.rgba', clips[0], 12, log)
        # The frame scratch area may be a RAM disk. Keep the small logs
        # on the results volume and let TemporaryDirectory clear the source.
        for path in ('stdout.txt', 'stderr.txt'):
            shutil.copyfile(out/path, directory/(name+'-'+path))
        shutil.copyfile(ring/'ledger.txt', directory/(name+'-ledger.txt'))
        item = dict(trace=trace, omitted=omitted, colors=shown, enhanced=sources_used,
                    output=by_frame(out/'out.rgba', len(slots)), statistics=digest(log), slots=slots)
        report['cases'][name] = item


def compare(folder, original, name, report, prior, rows):
    for mode in ('rgss', 'off', 'policy'):
        if mode == 'policy':
            item = report['cases'][name]
            log = folder/(name+'-policy.jsonl')
        else:
            tag = name+'-zero-'+mode
            item = original['arms'][tag]
            log = prior/(tag+'.jsonl')
        require(digest(log) == item['statistics'], 'modified quality trace')
        data = [json.loads(line) for line in log.read_text().splitlines()]
        n = len(SCHEDULES[name])
        require([row['frame'] for row in data] == list(range(n)), 'broken timeline')
        delta = locks(item['trace'], item.get('omitted', ()), n)
        for window, group in windows('drs', name+'-zero'):
            score = summarize([data[i] for i in group])
            rows.append([name, mode, window, len(group), sum(delta[i] for i in group),
                         *[score[k] for k in FIELDS], score['classes']['hud']['mae'],
                         *score['worst32']])
        print(name, mode, sum(delta), 'locks, PSNR', round(summarize(data)['psnr'], 4), flush=True)


def main(trial, receipt, output):
    require(int(os.getenv('THOR_JOBS', '0')) > 0, 'use host_slots.py')
    verify(trial, receipt)
    worker, prior = trial/'worker', trial/'transitions/drs'
    build = load_build(worker)
    original = json.loads((prior/'report.json').read_text())
    require(original['build'] == build and original['complete'] and
            original['settings']['schedules'] == SCHEDULES, 'different DRS setup')
    output.mkdir(mode=0o700)
    panel = json.loads((trial/'checks.json').read_text())
    report = dict(complete=False, trial=receipt, worker=build, camera=original['settings'],
                  reference=original['reference'], cases={}, post_motion=panel['post_motion'],
                  drivers={p: digest(HERE/p) for p in (
                      'resize_policy.py', 'transitions.py', 'transition_workers.py', 'clips.py',
                      'measure.py', 'qualification_report.py', 'transition_summary.py')})
    rows = []
    record = output/'report.json'
    save(record, report)
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        sources(worker/'station', root, original)
        ref = root/'reference'
        ref.mkdir()
        first = labels('drs', 'off')[0]
        target = Clip(*DISPLAY, *DISPLAY, first.frames, first.fps, 'off')
        require(render(worker/'station', ref, target, reference=256) == original['renderer'] and
                check_reference(ref, target.ow*target.oh*target.frames) == original['reference'],
                'different supersampled camera reference')
        for name in ('fast', 'hold'):
            evaluate(root, original, worker, output, name, report)
            compare(output, original, name, report, prior, rows)
            save(record, report)
    verify(trial, receipt)
    require(load_build(worker) == build, 'changed worker')
    table = output/'quality.csv'
    write_table(table, ['schedule', 'mode', 'window', 'frames', 'locks', *FIELDS, 'hud_mae',
                        'worst_frame', 'worst32_mae', 'x', 'y'], rows)
    report.update(complete=True, table=digest(table))
    save(record, report)
    print('Resize policy', digest(record))


if __name__ == '__main__':
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('trial', type=Path)
    parser.add_argument('receipt')
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    os.umask(0o077)
    main(args.trial, args.receipt, args.output)
