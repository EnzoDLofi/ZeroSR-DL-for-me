"""Export paired game measurements only after checking the public or complete sealed receipt."""
from argparse import ArgumentParser
from collections import defaultdict
import os
from pathlib import Path

import delivery
import holdout
from instrument import digest, require
from isolated import local, plain
from motion_suite import EDGE_COLUMNS, edges
from qualification_report import verify
from split import BASE, FRAMES, one_cpu, stats
from summarize import write_table

SCORES = ['scene', 'arm', 'target', 'fit', 'available', 'goal', 'alpha', 'pairs', 'gradient',
          'change', 'over16_ppm', 'over32_ppm', 'jitter_slope', 'tracks', 'phase4_rms',
          'alternating_rms', 'range16']
PAIRS = ['scene', 'candidate', 'reference', 'target', 'fit', 'window', 'pairs',
         'delta_gradient', 'delta_change', 'delta_over16_ppm']
BLOCKS = {'16-23': range(16, 24), '16-19': range(16, 20), '20-23': range(20, 24)}


def windows(folder, data):
    """Group full four-phase cycles, preserving the exact scorer's common valid mask."""
    trace = plain(folder / 'split.txt')
    require(digest(trace) == data['trace_sha256'], 'changed motion trace')
    names = list(data['arms'])
    rows = defaultdict(dict)
    for line in trace.read_text().splitlines():
        if line.startswith('pair '):
            _, index, fit, t, *values = line.split()
            key = names[int(index)], fit
            require(int(t) not in rows[key], 'duplicate observation')
            rows[key][int(t)] = tuple(map(float, values))
    result = {}
    for name, modes in data['arms'].items():
        for fit, item in modes.items():
            if not item.get('matched', True):
                continue
            by_frame = rows.pop((name, fit))
            require(set(by_frame) == set(FRAMES), 'incomplete motion trace')
            blocks = {k: stats([by_frame[t] for t in window]) for k, window in BLOCKS.items()}
            require(blocks['16-23'] == item['late'], 'different score')
            result[name, fit] = blocks
    require(not rows, 'unassigned observation')
    return result


def severe(arms, name, fit):
    # The 32-code count is in the comparison bins. It can be absent
    # for a successful fit when archived Zero missed this gradient.
    if name == 'zero':
        row = next((v[fit]['regions']['all']['0'] for v in arms.values() if 'regions' in v[fit]), None)
        return 1e6 * row[5] / row[0] if row else None
    entry = arms[name][fit]
    if 'regions' in entry:
        row = entry['regions']['all']['0']
        return 1e6 * row[6] / row[0]
    return None


def reduce_shot(scene, folder, data, composite, candidates):
    target = 'minimum' if composite else 'vendor'
    arms = data['arms']
    blocks = windows(folder, data)
    scores, pairs = [], []
    for fit in (('split', 'exact') if composite else ('raw', 'split', 'exact')):
        goal = data['targets'].get(fit)
        for name, modes in arms.items():
            item = modes[fit]
            ok = item.get('matched', True)
            row = [scene, name, target, fit, int(ok), goal]
            if ok:
                late = item['late']
                tracks = item['trajectory']
                row.extend([item.get('alpha'), late['n'], late['gradient'], late['change'],
                            late['over16_ppm'], severe(arms, name, fit), late['jitter_slope'],
                            tracks['tracks'], tracks['four_rms'], tracks['alternating_rms'],
                            tracks['phase_range16']])
            scores.append(row + [None] * (len(SCORES) - len(row)))
        for candidate in candidates:
            for reference in BASE:
                if (candidate, fit) not in blocks or (reference, fit) not in blocks:
                    continue
                for window in BLOCKS:
                    trial = blocks[candidate, fit][window]
                    base = blocks[reference, fit][window]
                    require(trial['n'] == base['n'], 'different valid mask')
                    pairs.append([scene, candidate, reference, target, fit, window, trial['n'],
                                  *(trial[k] - base[k] for k in ('gradient', 'change', 'over16_ppm'))])
    return scores, pairs, list(edges(scene, data, target))


def inputs(a):
    holdout.owner(a.archive)
    if a.stage == 'pilot':
        # No archive audit here. Only re-read the pilot reference.
        holdout.owner(a.public)
        verify(a.public, a.receipt)
        state = delivery.read(a.public / 'checks.json')
        worker = state['candidate']['workers']['zero']
        require(digest(plain(a.archive / 'pilot-witness.json')) == delivery.pins()['pilot'],
                'different pilot')
        plan = {'order': ['trial'], 'binaries': {'trial': worker}, 'witnesses': delivery.pins()}
        sha = holdout.verify_trial(a.archive, a.public / 'pilot', 'pilot', plan)
        require(sha == state['pilot']['split'], 'pilot changed')
        return a.public, {'public': a.receipt}, plan['binaries'], {'pilot': sha}
    frozen, _ = delivery.packet(a)
    local(a.delivery)
    require(digest(plain(a.delivery)) == a.delivered and delivery.read(a.delivery) == delivery.report(a),
            'invalid delivery evidence')
    verified = plain(a.results / 'verified.json')
    require(digest(verified) == a.verification, 'changed evaluation')
    hashes = delivery.read(verified)['split_sha256']
    require(tuple(hashes) == holdout.TESTS, 'both shots required')
    return a.results, {'verification': a.verification, 'delivery': a.delivered}, frozen['binaries'], hashes


def export(a):
    holdout.owner(a.output.parent)
    for p in ('archive', 'public', 'packet', 'results', 'review'):
        if hasattr(a, p):
            require(not a.output.is_relative_to(getattr(a, p)), 'save outside the evidence folders')
    root, proof, candidates, hashes = inputs(a)
    tables = {'scores.csv': (SCORES, []), 'pairs.csv': (PAIRS, []), 'edges.csv': (EDGE_COLUMNS, [])}
    for name, sha in hashes.items():
        folder = root / name
        split = plain(folder / 'split.json')
        require(digest(split) == sha, 'different game split')
        data = delivery.read(split)
        for path, item, minimum in [(folder, data, False), (folder / 'minimum', data['minimum'], True)]:
            result = reduce_shot(name, path, item, minimum, candidates)
            for (_, rows), batch in zip(tables.values(), result, strict=True):
                rows.extend(batch)
        require(digest(split) == sha, 'game split changed')
    a.output.mkdir(mode=0o700)
    files = {}
    for name, (header, rows) in tables.items():
        path = a.output / name
        write_table(path, header, rows)
        files[name] = digest(path)
    return holdout.write(a.output / 'index.json', {'schema': 1, 'truth': None, 'receipts': proof,
                                                  'workers': candidates, 'shots': hashes, 'files': files})


if __name__ == '__main__':
    parser = ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='stage', required=True)
    pilot = commands.add_parser('pilot')
    final = commands.add_parser('sealed')
    pilot.add_argument('public', type=Path)
    for name in ('plan', 'packet', 'results', 'review', 'delivery'):
        final.add_argument(name, type=Path)
    for name in ('commitment', 'verification', 'motion', 'delivered'):
        final.add_argument('--' + name, required=True)
    for task in (pilot, final):
        task.add_argument('archive', type=Path)
        task.add_argument('output', type=Path)
        task.add_argument('--receipt', required=True)
    args = parser.parse_args()
    os.umask(0o077)
    one_cpu()
    print('Verified score tables', export(args))
