#!/usr/bin/env python3
"""Replay a frozen station capture with direct per-donor geometry visibility."""
from argparse import ArgumentParser
from collections import Counter, defaultdict
from contextlib import ExitStack
import csv
import json
import math
from pathlib import Path
import re
import subprocess
import tempfile
from types import SimpleNamespace

from build import HERE, digest
from clips import load_build, require
from measure import CLASSES
from run import check_reference, render, timeline
from station import PRIMARY, CASES
from station_cache import unpack
from summarize import write_table

METHODS = ('bilinear', 'current', 'prior', 'checked', 'unchecked', 'unchecked_prior')
COVER = ('hole', 'current_only', 'prior_only', 'both')
STATES = ('reset', 'visible', 'uncovered', 'entry')
STAGES = ('in_view', 'visible', 'footprint', 'source', 'identity', 'reciprocal', 'accepted')
ERRORS = ('n', 'absolute', 'squared', 'severe')


def read_bins(path, clip, warm):
    """Decode integer sufficient statistics. Every bin is disjoint within a frame."""
    totals = defaultdict(Counter)
    previous = -1
    seen = set()
    frames = Counter()
    with path.open() as file:
        for row in csv.DictReader(file):
            frame, state, coverage = int(row.pop('frame')), row.pop('state'), row.pop('coverage')
            kind, reactive = int(row.pop('kind')), int(row.pop('reactive'))
            require(0 <= frame < clip.frames and frame >= previous and state in STATES and coverage in COVER
                    and kind in (0, 1, 2, 3, 4, 5, 7) and reactive in (0, 1), 'invalid oracle bin')
            previous = frame
            key = (frame, state, coverage, kind, reactive)
            require(key not in seen, 'duplicate oracle bin')
            seen.add(key)
            age_limit = min(3, frame - max(t for t in clip.resets if t <= frame))
            require((state == 'reset') == (age_limit == 0), 'invalid reset state')
            d = {k: int(v) for k, v in row.items()}
            n = d['pixels']
            require(n > 0 and min(d.values()) >= 0 and d['bilinear_n'] == n, 'invalid oracle counts')
            frames[frame] += n
            cur = n if coverage in ('current_only', 'both') else 0
            old = n if coverage in ('prior_only', 'both') else 0
            require(d['current_n'] == cur == d['accepted0'] and d['prior_n'] == old
                    and d['checked_n'] == max(cur, old)
                    and d['checked_n'] <= d['unchecked_n'] <= n
                    and old <= d['unchecked_prior_n'] <= n, 'wrong supported-pixel count')
            for age in range(4):
                v, s, g, a, b, c, z = (d[f'{stage}{age}'] for stage in STAGES)
                eligible = d[f'eligible{age}'] = n if age <= age_limit else 0
                require(0 <= z <= c <= b <= a <= g <= v <= eligible and z <= s <= v,
                        'inconsistent per-donor visibility')
                if age == 0:
                    require(s == n, 'missing current center')
                if age == 1:
                    require((v, s) == {'reset': (0, 0), 'visible': (n, n), 'uncovered': (n, 0),
                                       'entry': (0, 0)}[state], 'incorrect disocclusion class')
            # Do not assign zero error to a hole. Evaluate fixed replacements
            # separately and compare visibility on exactly the supported subset.
            d[coverage] = n
            for k in ERRORS:
                d['filled_' + k] = d[('checked_' if d['checked_n'] else 'bilinear_') + k]
                d['unchecked_on_checked_' + k] = d['unchecked_' + k] if d['checked_n'] else 0
            groups = ['all', state, coverage, 'class-' + CLASSES[kind], 'reactive' if reactive else 'plain']
            for window in (('whole', 'settled') if frame >= warm else ('whole',)):
                for group in groups:
                    totals[(window, group)].update(d)
    require(set(frames) == set(range(clip.frames)) and max(frames.values()) <= clip.ow * clip.oh,
            'incomplete oracle sequence')
    return totals


def tables(totals, prefix, donors, support, quality):
    for (window, group), d in sorted(totals.items()):
        key = [*prefix, window, group]
        n = d['pixels']
        require(n == sum(d[k] for k in COVER), 'coverage accounting')
        support.append([*key, n, *[d[k] for k in COVER]])
        for age in range(4):
            donors.append([*key, age, d[f'eligible{age}'], *[d[f'{k}{age}'] for k in STAGES]])
        for name in (*METHODS, 'unchecked_on_checked', 'filled'):
            count, absolute, squared, severe = (d[name + '_' + k] for k in ERRORS)
            quality.append([*key, name, count, count / n,
                            absolute / (3 * count) if count else None,
                            10 * math.log10(255**2 * 3 * count / squared) if squared else None,
                            1e6 * severe / count if count else None])


def run_case(bin_dir, output, name, record, pattern, cache):
    setup = SimpleNamespace(bin=bin_dir, **record['settings'])
    require(setup.scene == 'station' and not setup.resize, 'station timelines only')
    clip, = timeline(setup, pattern)
    folder = output / (name + '-' + pattern)
    folder.mkdir()
    bins = folder / 'raw.csv'
    with tempfile.TemporaryDirectory(dir=output) as temp, ExitStack() as stack:
        path = Path(temp)
        if cache is not None:
            archive = cache / name
            require(digest(archive / 'report.json') == record['report_sha256'], 'different cache control')
            src, ref = stack.enter_context(unpack(archive, path, record, full=True))
            # Reuse all reference witnesses. Only the rotated-grid inputs are
            # cached, so a different requested pattern regenerates sources.
            for f in ref.iterdir():
                (path / f.name).symlink_to(f.absolute())
            if pattern == 'rgss':
                for f in src.iterdir():
                    (path / f.name).symlink_to(f.absolute())
            else:
                render(setup, clip, path, False)
        else:
            render(setup, clip, path, True)
        reference = check_reference(path, clip.ow * clip.oh * clip.frames)
        files = clip.inspect(path)
        require(reference == record['reference'], 'different oracle reference')
        require(files == record['sources'][pattern][0]['files'], 'different oracle sources')
        with bins.open('x') as dest:
            result = subprocess.run([bin_dir / 'oracle', path, setup.camera, str(setup.seed), setup.effect],
                                    text=True, stdout=dest, stderr=subprocess.PIPE)
        (folder / 'trace.txt').write_text(result.stderr)
        require(result.returncode == 0, result.stderr)
    seen = re.findall(r'oracle scored=(\d+) excluded_hud=(\d+) geometry_disagreement=(\d+) excluded_edge=(\d+)', result.stderr)
    require(len(seen) == 1, 'missing geometry check')
    scored, excluded, mismatch, edge = map(int, seen[0])
    require(mismatch == 0, 'changed ordinary-program center rays')
    totals = read_bins(bins, clip, setup.warm)
    require(scored == totals['whole', 'all']['pixels'] and
            scored + excluded + mismatch + edge == clip.ow * clip.oh * clip.frames, 'pixel accounting')
    report = dict(report_sha256=record['report_sha256'], bins_sha256=digest(bins), scored=scored,
                  excluded_hud=excluded, geometry_disagreement=mismatch, excluded_edge=edge)
    return totals, report


def main(args):
    info = json.loads(args.provenance.read_text())
    meta = {'provenance_sha256': digest(args.provenance), 'build': load_build(args.bin),
            'driver_sha256': digest(HERE / 'oracle.py'), 'captures': {}}
    require(len(args.cases) == len(set(args.cases)) and len(args.patterns) == len(set(args.patterns)),
            'duplicate case or pattern')
    args.output.mkdir(mode=0o700)
    donors, support, quality = [], [], []
    for name in args.cases:
        record = info['captures'][name]
        for pattern in args.patterns:
            print('Analyzing', name, pattern, flush=True)
            totals, report = run_case(args.bin, args.output, name, record, pattern, args.cache)
            meta['captures'][name + '-' + pattern] = report
            tables(totals, [name, pattern], donors, support, quality)
    key = ['case', 'pattern', 'window', 'group']
    write_table(args.output / 'donors.csv', [*key, 'age', 'eligible', *STAGES], donors)
    write_table(args.output / 'coverage.csv', [*key, 'pixels', *COVER], support)
    write_table(args.output / 'errors.csv',
                [*key, 'method', 'supported', 'fraction', 'mae', 'psnr', 'severe_ppm'], quality)
    (args.output / 'audit.json').write_text(json.dumps(meta, indent=2, sort_keys=True) + '\n')


if __name__ == '__main__':
    p = ArgumentParser(description=__doc__)
    p.add_argument('bin', type=Path)
    p.add_argument('provenance', type=Path)
    p.add_argument('output', type=Path)
    p.add_argument('--patterns', nargs='+', choices=('rgss', 'off', 'halton'), default=['rgss', 'off'])
    p.add_argument('--cases', nargs='+', choices=tuple(CASES), default=list(PRIMARY))
    p.add_argument('--cache', type=Path, help='verified station_cache.py pack of the requested paths')
    main(p.parse_args())
