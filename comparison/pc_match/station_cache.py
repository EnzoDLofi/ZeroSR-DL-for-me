#!/usr/bin/env python3
"""Verified station storage and one-arm candidate replay, without rerendering."""
from argparse import ArgumentParser
from contextlib import ExitStack, contextmanager
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from types import SimpleNamespace

from build import HERE, digest
from clips import load_build, require, run_zero
from run import TRUTH, check_reference, render, save, score, timeline
from station import PRIMARY, CASES
from station_checks import SOURCE
import phase
from summarize import write_table


def reference(folder):
    data = json.loads((folder / 'report.json').read_text())
    setup = SimpleNamespace(**data['settings'])
    require(data['complete'] and setup.scene == 'station' and not setup.resize, 'need complete station run')
    require(set(data['reference']) == set(TRUTH), 'incomplete station reference')
    require(set(data['sources']['rgss'][0]['files']) == SOURCE, 'incomplete station inputs')
    return data, setup


def prepare_case(tools, source, folder):
    data, setup = reference(source)
    clip, = timeline(setup, 'rgss')
    setup.bin = tools
    folder.mkdir(mode=0o700)
    with tempfile.TemporaryDirectory(dir=folder) as scratch:
        raw = Path(scratch)
        render(setup, clip, raw, True)
        files = clip.inspect(raw)
        require(files == data['sources']['rgss'][0]['files'], 'different station sources')
        require(check_reference(raw, clip.ow * clip.oh * clip.frames) == data['reference'],
                'different station truth')
        for name in [*files, *TRUTH]:
            with (folder / (name + '.zst')).open('xb') as dst:
                subprocess.run(['zstd', '-q', '-3', '--single-thread', '-c', raw / name],
                               stdout=dst, check=True)
    shutil.copyfile(source / 'report.json', folder / 'report.json')
    return digest(folder / 'report.json')


@contextmanager
def unpack(folder, temporary, data, full=False, coverage=False):
    """Keep scorer references in anonymous Linux files, never in a game or provider path."""
    ref = temporary / 'ref'
    ref.mkdir()
    src = temporary / 'src'
    src.mkdir()
    files = data['sources']['rgss'][0]['files']
    with ExitStack() as stack:
        for name, sha in {**files, **data['reference']}.items():
            if not full and name not in TRUTH and name not in ('in.rgba', 'ledger.txt'):
                continue
            path = (ref if name in TRUTH else src) / name
            if name in TRUTH:
                if not full and not coverage and name == 'coverage.r8':
                    continue
                descriptor = os.memfd_create('station-' + name)
                stream = stack.enter_context(os.fdopen(descriptor, 'wb'))
                path.symlink_to(Path('/proc') / str(os.getpid()) / 'fd' / str(descriptor))
            else:
                stream = stack.enter_context(path.open('xb'))
            subprocess.run(['zstd', '-q', '-d', '-c', folder / (name + '.zst')], stdout=stream, check=True)
            require(digest(path) == sha, 'bad cached ' + name)
        yield src, ref


def run_case(tools, candidate, build, folder, output, retain, recenter, pack=False,
             phase_bin=None, phase_matched=False):
    data, setup = reference(folder)
    setup.output, setup.bin = output, tools
    setup.retain = ['zero-accum'] if retain else []
    setup.pack = ['zero-accum'] if pack else []
    setup.phase_bin, setup.phase_matched = phase_bin, phase_matched
    setup.input, setup.display = tuple(setup.input), tuple(setup.display)
    clip, = timeline(setup, 'rgss')
    output.mkdir(mode=0o700)
    baseline = data['results']['zero-accum']
    params, = baseline['segments']
    driver = {k: digest(HERE / k) for k in ('station_cache.py', 'clips.py', 'run.py', 'measure.py')}
    if phase_bin:
        driver['phase.py'] = digest(HERE / 'phase.py')
    if pack:
        driver['streams.py'] = digest(HERE / 'streams.py')
    report = {k: data[k] for k in ('settings', 'textures', 'reference', 'schema')}
    report.update(build=build, sources={'rgss': data['sources']['rgss']}, driver=driver,
                  previous_report_sha256=digest(folder / 'report.json'), complete=False)
    save(output / 'report.json', report)
    with tempfile.TemporaryDirectory(dir=output) as scratch:
        root = Path(scratch)
        with unpack(folder, root, data, coverage=bool(phase_bin)) as (src, ref):
            trace = run_zero(candidate, clip, src, root / 'call', True, params['sharp'],
                             params['grid'], recenter)
            for log in ('stdout.txt', 'stderr.txt'):
                path = root / 'call' / log
                if path.exists():
                    path.replace(output / log)
            result = score(setup, ref, root / 'call' / 'out.rgba', 'zero-accum', [trace])
    report.update(results={'zero-accum': result}, complete=True)
    save(output / 'report.json', report)
    return baseline, result


def play(args, names, tools):
    index = json.loads((args.cache / 'index.json').read_text())
    require(tools['bin_sha256']['metrics'] == index['metrics'] and
            tools['bin_sha256']['station'] == index['station'], 'different metrics or post HUD tool')
    require(not args.retain or args.retain in names, 'retain only a scheduled scene')
    candidate = args.candidate.resolve()
    if candidate.is_file():
        require(not args.recenter, 'use a build.py directory for recenter capability detection')
        build = {'schema': 1, 'bin_sha256': {'zero': digest(candidate)}}
        path = args.output / 'bin'
        path.mkdir()
        (path / 'zero').symlink_to(candidate)
        candidate = path
    else:
        build = load_build(candidate)
    build['scoring_bin_sha256'] = {k: index[k] for k in ('metrics', 'station')}
    phase_bin = getattr(args, 'phase_bin', None)
    matched = getattr(args, 'phase_matched', False)
    require(not matched or phase_bin, 'matched cycles need --phase-bin')
    if phase_bin:
        phase_build = phase.verify_phase_build(phase_bin)
    commands, rows, cycles = [], [], []
    for name in sorted(names, key=lambda n: n == args.retain):
        print(name, flush=True)
        folder = args.cache / name
        require(digest(folder / 'report.json') == index['cases'][name], 'different cached control')
        require(digest(candidate / 'zero') == build['bin_sha256']['zero'], 'candidate changed mid-run')
        baseline, result = run_case(args.tools, candidate, build, folder, args.output / name,
                                    name == args.retain, args.recenter, getattr(args, 'pack', False),
                                    phase_bin, matched)
        if phase_bin:
            require(result['phase_sha256'] == phase_build['bin_sha256']['phase'], 'changed phase binary')
            cycles.extend([[name, *values] for values in result['cycles']])
        same = result['sha256'] == baseline['sha256']
        require(same or not args.expect_identical, 'unexpected candidate change ' + name)
        commands.append([name, sys.argv])
        for window in ('whole', 'settled'):
            for metric in ('mae', 'psnr', 'flicker', 'severe_ppm', 'detail', 'linear_rmse'):
                a, b = baseline[window][metric], result[window][metric]
                rows.append([name, window, metric, a, b, b-a if None not in (a, b) else None, int(same)])
    save(args.output / 'commands.json', commands)
    if cycles:
        write_table(args.output / 'cycles.csv', ['case', *phase.HEADER], cycles)
    write_table(args.output / 'changes.csv',
                ['case', 'window', 'metric', 'control', 'candidate', 'candidate_minus_control', 'same_image'],
                rows)


def main(args):
    names = args.cases or list(PRIMARY)
    require(len(set(names)) == len(names), 'duplicate scene')
    tools = load_build(args.tools)
    resume = args.action == 'pack' and args.resume
    args.output.mkdir(mode=0o700, exist_ok=resume)
    if args.action == 'pack':
        manifest = args.output / 'index.json'
        index = {k: tools['bin_sha256'][k] for k in ('metrics', 'station')}
        index['cases'] = {}
        if resume and manifest.is_file():
            index = json.loads(manifest.read_text())
            require(all(tools['bin_sha256'][k] == index[k] for k in ('station', 'metrics')),
                    'different cache tools')
        for name in names:
            print('Packing', name, flush=True)
            source = args.source / name
            record, _ = reference(source)
            require(all(record['build']['bin_sha256'][tool] == index[tool] for tool in ('station', 'metrics')),
                    'different station renderer or scorer')
            if name in index['cases']:
                require(digest(source / 'report.json') == index['cases'][name] ==
                        digest(args.output / name / 'report.json'), 'different cached predecessor')
                continue
            with tempfile.TemporaryDirectory(dir=args.output) as staging:
                folder = Path(staging) / name
                index['cases'][name] = prepare_case(args.tools, source, folder)
                folder.rename(args.output / name)
            save(manifest, index)
    else:
        play(args, names, tools)


if __name__ == '__main__':
    p = ArgumentParser(description=__doc__)
    tasks = p.add_subparsers(dest='action', required=True)
    pack = tasks.add_parser('pack', help='render and verify a frozen suite once')
    pack.add_argument('source', type=Path)
    pack.add_argument('--resume', action='store_true', help='verify the same completed cases and extend')
    run = tasks.add_parser('run', help='score a single candidate on the cached RGSS inputs')
    run.add_argument('cache', type=Path)
    run.add_argument('candidate', type=Path, help='chain_replay executable or build.py directory')
    run.add_argument('--recenter', action='store_true')
    run.add_argument('--expect-identical', action='store_true')
    run.add_argument('--retain', choices=tuple(CASES))
    run.add_argument('--phase-bin', type=Path, help='complete-track cycle diagnostic from build.py --phase')
    run.add_argument('--phase-matched', action='store_true', help='also normalize cycle contrast')
    run.add_argument('--pack', action='store_true', help='retain other candidate images as verified .zst')
    for task in (pack, run):
        task.add_argument('tools', type=Path, help='baseline directory containing station and metrics')
        task.add_argument('output', type=Path)
        task.add_argument('--cases', choices=tuple(CASES), nargs='+')
    main(p.parse_args())
