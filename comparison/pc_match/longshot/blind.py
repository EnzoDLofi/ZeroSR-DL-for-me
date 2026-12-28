"""Private offline blind review of the cold-start replay arms on a single RGSS take."""
import argparse
import json
import os
import secrets
import sys
from pathlib import Path

from instrument import HERE, digest, require
from isolated import local, plain

sys.path.insert(0, str(HERE.parent))
from review import build_tracks


def identities(replay, receipt, candidate=None, *, four=False):
    require(not four or candidate, 'four tracks require a retained candidate')
    proof = json.loads(plain(receipt).read_text())
    report = plain(replay / 'report.json')
    record = json.loads(report.read_text())
    sha = digest(report)
    require(proof['report_sha256'] == sha and proof['take_sha256'] == record['source'] and
            record['complete'] and record['truth'] is None and record['label'] == 'rgss' and
            proof['pattern'] == 'rgss' and proof['active_runtime'] and proof['graceful'],
            'different review receipt')
    clip = record['clip']
    setup = {'display': [clip['ow'], clip['oh']], 'fps': clip['fps'], 'frames': clip['frames']}
    paths = []
    for key in ('zero', 'dlss', 'fsr4'):
        arm = record['arms'][key]
        require(arm['rgba_sha256'] == proof['output'][key], 'unaligned review output')
        if four or not candidate or key == 'zero':
            paths.append((key, plain(replay / key / 'out.rgba'), sha, {'sha256': arm['rgba_sha256']}))
    if candidate:
        paired = plain(candidate / 'report.json')
        test = json.loads(paired.read_text())
        require(test['reference'] == sha and test['source'] == record['source'] and test['truth'] is None,
                'different candidate reference or input')
        paths.append(('candidate', plain(candidate / 'zero/out.rgba'), digest(paired),
                      {'sha256': test['candidate']['rgba_sha256']}))
    return setup, paths


def run(a):
    require(int(os.getenv('THOR_JOBS', '0')) >= 1, 'run under host_slots.py')
    os.sched_setaffinity(0, sorted(os.sched_getaffinity(0))[-1:])
    os.umask(0o077)
    for p in (a.replay, a.receipt, a.output.parent, a.candidate or a.replay):
        local(p)
        require(p.resolve() == p and not a.output.is_relative_to(a.replay), 'use distinct direct paths')
    require(a.output.parent.stat().st_uid == os.getuid() and not a.output.parent.stat().st_mode & 0o077,
            'use a private owner-only output area')
    setup, paths = identities(a.replay, a.receipt, a.candidate, four=a.four)
    build_tracks(a.output, a.seed, setup, paths)
    print('PASS private blind review, decoded RGB verified')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for field in ('replay', 'receipt', 'output'):
        parser.add_argument(field, type=Path)
    parser.add_argument('--candidate', type=Path, help='score_zero.py --retain output, paired with Zero')
    parser.add_argument('--four', action='store_true', help='include both integrated controls with candidate')
    parser.add_argument('--seed', type=int, default=secrets.randbits(63))
    args = parser.parse_args()
    for key, val in vars(args).items():
        if isinstance(val, Path):
            setattr(args, key, Path(os.path.abspath(val)))
    run(args)
