"""Bind the public worker and its optional post-motion delivery to a sealed comparison."""
from argparse import ArgumentParser
import json
import os
from pathlib import Path
import sys

import holdout
from instrument import HERE, digest, require
from isolated import local, plain
from review_holdout import sealed
from split import one_cpu

sys.path.insert(0, str(HERE.parent))
from post_mode import usage
from qualification_report import verify
from qualify import pilot_gate


def read(path):
    return json.loads(plain(path).read_text())


def pins():
    return {k: sha for k, (_, sha) in holdout.PINS.items()}


def scripts():
    return {n: digest(HERE / n) for n in (*holdout.TOOLS, 'delivery.py', 'review_holdout.py',
                                          'blind.py', 'ballot_set.py', '../review.py',
                                          '../review.html', '../ballot.py', '../repeat.py',
                                          'motion_suite.py', 'shot_scores.py', '../summarize.py',
                                          '../post_mode.py', '../qualify.py', '../qualification_report.py')}


def delivery(folder, expected, enabled):
    trace = plain(folder / 'stdout.txt')
    log = plain(folder / 'stderr.txt')
    rows = [r.split() for r in trace.read_text().splitlines()]
    require(len(rows) == 24 and all(len(r) in (5, 8) and int(r[0]) == i and
                                    int(r[2]) == expected['verdict'][i] and
                                    int(r[3]) == expected['locked_total'][i]
                                    for i, r in enumerate(rows)) and
            sum(len(r) == 8 for r in rows) == expected['voted'], 'different controller history')
    return {'locked': expected['locked_total'][-1], 'enhanced': usage(log, enabled, 24),
            'stdout': digest(trace), 'stderr': digest(log)}


def nominate(a):
    # This stage can only select the public development pilot.
    names = [n for n, *_ in a.candidate]
    holdout.names_valid(names)
    holdout.owner(a.archive)
    witness = plain(a.archive / 'pilot-witness.json')
    require(digest(witness) == pins()['pilot'], 'changed pilot')
    result = {}
    for name, worker, public, receipt in a.candidate:
        binary, root = Path(worker), Path(public)
        local(binary)
        holdout.owner(root)
        verify(root, receipt)
        state = read(root / 'checks.json')
        enhanced = state['post_motion']
        sha = digest(plain(binary))
        pilot = root / 'pilot'
        require(type(enhanced) is bool and state['candidate']['workers']['zero'] == sha and
                pilot_gate(pilot, binary, enhanced) == state['pilot'], 'wrong pilot worker or mode')
        frozen = {'witnesses': pins(), 'order': ['trial'], 'binaries': {'trial': sha}}
        split = holdout.verify_trial(a.archive, pilot, 'pilot', frozen)
        trial = read(pilot / 'trial/report.json')
        values = delivery(pilot / 'trial/zero', trial['candidate'], enhanced)
        require(all(values[k] == state['pilot'][k] for k in ('locked', 'enhanced')) and
                split == state['pilot']['split'], 'different public delivery')
        result[name] = {'worker': sha, 'public': receipt, 'post_motion': enhanced,
                        'pilot': values, 'split': split}
    require(len(set(row['worker'] for row in result.values())) == len(result), 'duplicate workers')
    return {'schema': 1, 'order': names, 'candidates': result, 'tools': scripts(), 'witnesses': pins()}


def packet(a):
    local(a.plan)
    require(digest(plain(a.plan)) == a.receipt, 'different nomination')
    plan = read(a.plan)
    require(plan['schema'] == 1 and plan['tools'] == scripts() and plan['witnesses'] == pins(),
            'changed scripts or pins')
    frozen = holdout.check(a.packet, a.commitment, pins())
    candidates = plan['candidates']
    require(frozen['order'] == plan['order'] == list(candidates) and
            frozen['binaries'] == {name: row['worker'] for name, row in candidates.items()},
            'packet differs from public nominations')
    return frozen, candidates


def report(a):
    frozen, candidates = packet(a)
    for folder in (a.archive, a.results, a.review):
        holdout.owner(folder)
    require(sealed(a) == frozen, 'different completed comparison')
    # Read only the comparison identities and replay receipts. Never decode
    # an answer key or emit the private assignment, review seed or page names.
    proof = plain(a.review / 'private/receipt.json')
    require(digest(proof) == a.motion, 'wrong motion review')
    summary = read(proof)
    require(summary['commitment'] == a.commitment and summary['verification'] == a.verification,
            'review used a different comparison')
    result = {}
    for label in holdout.TESTS:
        result[label] = {}
        for name, candidate in candidates.items():
            trial = a.results / label / name
            arm = read(trial / 'report.json')['candidate']
            repeat = a.review / 'private' / label / name
            first, second = [delivery(d, arm, candidate['post_motion']) for d in (trial / 'zero', repeat)]
            require(first['enhanced'] == second['enhanced'], 'different repeated delivery')
            bound = summary['replays'][label][name]
            require(bound['sha256'] == arm['rgba_sha256'] and
                    all(bound[s] == {k: row[k] for k in ('stdout', 'stderr')}
                        for s, row in (('scored', first), ('review', second))), 'review logs changed')
            result[label][name] = {'rgba': arm['rgba_sha256'], 'scored': first, 'review': second}
    require(digest(proof) == a.motion and packet(a) == (frozen, candidates), 'changed review or worker')
    return {'schema': 1, 'nomination': a.receipt, 'commitment': a.commitment,
            'verification': a.verification, 'motion': a.motion, 'takes': result}


if __name__ == '__main__':
    parser = ArgumentParser(description=__doc__)
    stages = parser.add_subparsers(dest='stage', required=True)
    plan = stages.add_parser('nominate')
    plan.add_argument('archive', type=Path)
    plan.add_argument('--candidate', nargs=4, metavar=('NAME', 'WORKER', 'PUBLIC', 'RECEIPT'),
                      action='append', required=True)
    check = stages.add_parser('check')
    close = stages.add_parser('report')
    for task in (check, close):
        task.add_argument('plan', type=Path)
        task.add_argument('packet', type=Path)
        task.add_argument('--receipt', required=True)
        task.add_argument('--commitment', required=True)
    for name in ('archive', 'results', 'review'):
        close.add_argument(name, type=Path)
    close.add_argument('--verification', required=True)
    close.add_argument('--motion', required=True)
    for task in (plan, close):
        task.add_argument('output', type=Path)
    args = parser.parse_args()
    os.umask(0o077)
    one_cpu()
    if args.stage == 'check':
        packet(args)
        print('Verified frozen nomination', args.receipt)
    else:
        holdout.owner(args.output.parent)
        sources = [args.archive]
        if args.stage == 'nominate':
            sources.extend(Path(r[2]) for r in args.candidate)
        else:
            sources.extend([args.results, args.review, args.packet])
        require(all(not args.output.is_relative_to(root) for root in sources),
                'save records outside the evidence folders')
        data = nominate(args) if args.stage == 'nominate' else report(args)
        print(args.stage, holdout.write(args.output, data))
