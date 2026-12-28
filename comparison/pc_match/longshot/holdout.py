"""Verify the owner's three private packets. Freeze candidates before opening either warm take."""
import argparse
import json
import os
import re
import shutil
from contextlib import redirect_stdout
from datetime import UTC, datetime
from pathlib import Path

from instrument import HERE, digest, require
from isolated import local, plain
from receipt import receipts
from split import BASE, one_cpu, print_results, summary, targets
from split import frozen as load_scores
from split import run as split_run

PINS = {
    'pilot': (7, '9afba27bda0e495471b5844bf5c7f0f7a30ac2dff2fb82bbdbc19a957f86df8e'),
    'warm1': (8, 'bb496c2e7d83d7ee4962765caf1741053db0ef21b3f89b173db8b82533403af7'),
    'warm2': (9, '0c93c1d6d10fbe886cb63d0aea86e7e7b457785111e32123d8385436b08d6ea9'),
}
TESTS = ('warm1', 'warm2')
TOOLS = ('holdout.py', 'receipt.py', 'instrument.py', 'isolated.py', 'relink.py', 'pack.py', 'compare.py',
         'consistency.cpp', 'score_zero.py', 'split.py', 'split.cpp', 'regions.hpp', 'surfaces.hpp',
         '../clips.py', '../build.py')
POLICY = {'pattern': 'rgss', 'chronological': True, 'calibration': [8, 16], 'evaluation': [16, 24],
          'targets': ['vendor-minimum', 'all-minimum'], 'controls': list(BASE), 'sharpening': 0, 'grid': 'any'}


def now():
    return datetime.now(UTC).isoformat()


def owner(folder):
    local(folder)
    require(folder == folder.resolve() and folder.is_dir() and folder.stat().st_uid == os.getuid()
            and not folder.stat().st_mode & 0o077, 'expected a direct private owner directory')


def write(path, record):
    with path.open('x') as out:
        json.dump(record, out, indent=2, allow_nan=False)
        out.write('\n')
    return digest(path)


def audit(archive):
    owner(archive)
    # Compare all pins first. No filenames, game statistics or per-take
    # output values are emitted at this stage.
    for label, (_, sha) in PINS.items():
        witness = plain(archive / f'{label}-witness.json')
        require(digest(witness) == sha, 'changed private witness')
    for label, (n, sha) in PINS.items():
        witness = archive / f'{label}-witness.json'
        folders = [archive / s for s in (f'take{n}', label, f'replay-{label}')]
        for folder in folders:
            owner(folder)
        observed = receipts(*folders)
        require(json.loads(json.dumps(observed, allow_nan=False)) == json.loads(witness.read_text()) and
                digest(plain(witness)) == sha, 'different archived evidence')
    return {label: sha for label, (_, sha) in PINS.items()}


def names_valid(names):
    require(0 < len(names) <= 8 and len(set(names)) == len(names) and
            all(re.fullmatch('[a-z][a-z0-9_-]{0,24}', n) and n not in (*BASE, 'minimum', 'split')
                for n in names), 'need one to eight distinct non-reserved candidate aliases')


def identity(folder, names, witnesses):
    names_valid(names)
    candidates = {}
    for name in names:
        path = plain(folder / name)
        with path.open('rb') as src:
            require(path.stat().st_mode & 0o777 == 0o500 and path.stat().st_nlink == 1 and
                    path.stat().st_size <= 64 << 20 and src.read(4) == b'\x7fELF',
                    'expected standalone read-only executable copy')
        candidates[name] = digest(path)
    require(len(set(candidates.values())) == len(names), 'duplicate candidate binaries')
    return {'schema': 1, 'truth': None, 'tests': list(TESTS), 'witnesses': witnesses, 'policy': POLICY, 'order': names,
            'binaries': candidates, 'tools': {n: digest(HERE / n) for n in TOOLS}}


def freeze(archive, packet, programs):
    names = [name for name, _ in programs]
    names_valid(names)
    owner(packet.parent)
    witnesses = audit(archive)
    packet.mkdir(mode=0o700)
    for name, source in programs:
        local(source)
        sha = digest(plain(source))
        require(os.access(source, os.X_OK) and 0 < source.stat().st_size <= 64 << 20, 'unexpected binary')
        target = packet / name
        with source.open('rb') as src, target.open('xb') as dst:
            shutil.copyfileobj(src, dst)
        target.chmod(0o500)
        require(digest(plain(source)) == digest(target) == sha, 'candidate changed during freeze')
    record = dict(frozen_utc=now(), **identity(packet, names, witnesses))
    return write(packet / 'freeze.json', record)


def check(packet, commitment, witnesses):
    owner(packet)
    path = plain(packet / 'freeze.json')
    require(digest(path) == commitment, 'wrong freeze commitment')
    data = json.loads(path.read_text())
    frozen = data.pop('frozen_utc')
    require(datetime.fromisoformat(frozen).tzinfo is not None and
            data == identity(packet, data['order'], witnesses) and digest(path) == commitment,
            'changed witnesses, worker, metrics or policy after freeze')
    return data


def scores(archive, label, folder, frozen, record):
    reference = archive / f'replay-{label}'
    proof = json.loads(plain(archive / f'{label}-witness.json').read_text())
    report = plain(reference / 'report.json')
    require(digest(report) == proof['report_sha256'], 'reference changed')
    baseline = json.loads(report.read_text())
    control = baseline['arms']['zero']
    values = load_scores(reference, BASE, baseline['metrics'])
    for key in BASE:
        require(record['inputs'][key] == {'rgba_sha256': proof['output'][key]}, 'different control stream')
    for name in frozen['order']:
        path = plain(folder / name / 'report.json')
        data = json.loads(path.read_text())
        arm = data['candidate']
        require(data['truth'] is None and data['reference'] == proof['report_sha256'] and
                data['source'] == proof['take_sha256'] and data['binary_sha256'] == frozen['binaries'][name]
                and data['metrics']['binary'] == baseline['metrics']['binary'] and
                all(arm[k] == control[k] for k in ('provider', 'sharp', 'temporal', 'grid', 'recenter_option'))
                and record['inputs'][name] == {'report_sha256': digest(path), 'binary_sha256': data['binary_sha256'],
                                               'rgba_sha256': arm['rgba_sha256'], 'locked': arm['locked_total'][-1]},
                'different candidate, options or source')
        values.update({(name, t): row for (_, t), row in load_scores(
            folder / name, ('zero',), data['metrics']).items()})
    names = list(record['arms'])
    for item, path, controls in ((record, folder, ('dlss', 'fsr4')), (record['minimum'], folder / 'minimum', names)):
        goal = targets(values, controls)
        require(item['inputs'] == record['inputs'] and item['targets'] == goal and
                item['arms'] == summary(plain(path / 'split.txt'), names, values, goal),
                'inconsistent phase, tail or gradient statistics')


def verify_trial(archive, folder, label, frozen):
    path = plain(folder / 'split.json')
    report = json.loads(path.read_text())
    for mode, directory in ((report, folder), (report['minimum'], folder / 'minimum')):
        expected = ['zero', *frozen['order'], *(k for k in BASE if k != 'zero')]
        require(mode['receipt_sha256'] == frozen['witnesses'][label] and mode['truth'] is None and
                list(mode['arms']) == expected and list(mode['inputs']) == expected and
                mode['trace_sha256'] == digest(plain(directory / 'split.txt')) and
                mode['binary_sha256'] == digest(plain(directory / 'split')) and
                all(mode['inputs'][n]['binary_sha256'] == sha for n, sha in frozen['binaries'].items()) and
                all(mode['arms'][n]['raw'] == report['arms'][n]['raw'] for n in expected),
                'missing control, output or changed analysis')
    scores(archive, label, folder, frozen, report)
    return digest(path)


def evaluate(archive, packet, commitment, output):
    owner(output.parent)
    require(not output.is_relative_to(packet), 'keep results outside the frozen packet')
    witnesses = audit(archive)
    frozen = check(packet, commitment, witnesses)
    output.mkdir(mode=0o700)
    opening = write(output / 'opened.json', dict(opened_utc=now(), commitment=commitment, **frozen))
    # Keep every trial private until all takes, inputs and executables
    # have been checked a final time. On failure, reuse the same freeze.
    reports = {}
    for label in TESTS:
        require(check(packet, commitment, witnesses) == frozen, 'changed frozen packet')
        job = argparse.Namespace(source=archive / label, reference=archive / f'replay-{label}',
                                 receipt=archive / f'{label}-witness.json', output=output / label,
                                 candidate=[], binary=[(n, packet / n) for n in frozen['order']],
                                 all=True, minimum=True, retain=False)
        with (output / f'{label}.log').open('x') as log, redirect_stdout(log):
            split_run(job)
        reports[label] = verify_trial(archive, job.output, label, frozen)
    require(check(packet, commitment, audit(archive)) == frozen and
            digest(plain(output / 'opened.json')) == opening and
            all(verify_trial(archive, output / k, k, frozen) == reports[k] for k in TESTS), 'evidence changed')
    result = write(output / 'verified.json', {'completed_utc': now(), 'commitment': commitment,
                                              'opened_sha256': opening, 'split_sha256': reports})
    print('PASS both takes', result)
    for label in TESTS:
        report = json.loads((output / label / 'split.json').read_text())
        for tag, data in (('vendor minimum', report), ('all-output minimum', report['minimum'])):
            print(label, tag, data['targets'])
            print_results(data)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('archive', type=Path)
    tasks = parser.add_subparsers(dest='action', required=True)
    tasks.add_parser('audit')
    plan = tasks.add_parser('freeze')
    plan.add_argument('packet', type=Path)
    plan.add_argument('--binary', nargs=2, action='append', required=True, metavar=('NAME', 'CHAIN'))
    test = tasks.add_parser('evaluate')
    test.add_argument('packet', type=Path)
    test.add_argument('output', type=Path)
    test.add_argument('--commitment', required=True)
    args = parser.parse_args()
    os.umask(0o077)
    one_cpu()
    if args.action == 'audit':
        print('PASS archive', audit(args.archive))
    elif args.action == 'freeze':
        print('Frozen commitment', freeze(args.archive, args.packet, [(n, Path(p)) for n, p in args.binary]))
    else:
        evaluate(args.archive, args.packet, args.commitment, args.output)
