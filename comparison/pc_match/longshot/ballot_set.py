"""Verify a complete local review before revealing the identities of any candidates."""
from argparse import ArgumentParser
from itertools import combinations
import json
import os
from pathlib import Path
import re
import sys

from instrument import HERE, digest, require
from isolated import local, plain
from split import one_cpu

sys.path.insert(0, str(HERE.parent))
from ballot import read_votes
from review import check_sequence

TRACKS = {f'track-{i}' for i in range(1, 5)}


def neutral(path):
    match = re.findall(r'^const scene = (.+);$', plain(path).read_text(), re.MULTILINE)
    require(len(match) == 1, 'missing review settings')
    scene = json.loads(match[0])
    order = scene['pairs']
    pairs = {frozenset(p) for p in combinations(TRACKS, 2)}
    require(len(order) == 6 and all(len(p) == 2 for p in order) and
            {frozenset(p) for p in order} == pairs, 'expected six distinct pairs')
    return {'id': scene['id'], 'order': order, 'pairs': order, 'settings': {
                'display': [scene['width'], scene['height']], 'frames': scene['frames'], 'fps': scene['fps']},
            'tracks': {name: {'arm': name} for name in TRACKS}, 'viewing': 'full-loops-v1'}


def decode(root, receipt, files):
    view = root / 'view'
    private = root / 'private'
    pages = {p.parent.name: p for p in sorted(view.glob('set-*/index.html'))}
    require(2 <= len(pages) <= 16 and len(pages) % 2 == 0 and len(files) == len(pages) and
            list(pages) == [f'set-{i+1:02d}' for i in range(len(pages))], 'need every completed set')
    ballots = {}
    for path in files:
        require(not path.resolve().is_relative_to(private.resolve()), 'use only downloaded ballots')
        payload = json.loads(plain(path).read_text())
        require(payload['id'] not in ballots, 'duplicate ballot')
        ballots[payload['id']] = (payload, digest(path))

    # Validate order, counters, completeness, issue labels and two separate
    # passes on each pair using only neutral display names.
    pending = {}
    for code, path in pages.items():
        setup = neutral(path)
        require(setup['id'] in ballots, 'wrong or missing ballot')
        payload, sha = ballots.pop(setup['id'])
        read_votes(setup, payload)
        pending[code] = (setup, payload, sha)

    proof = plain(private / 'receipt.json')
    require(digest(proof) == receipt, 'wrong review receipt')
    record = json.loads(proof.read_text())
    require(record['index'] == digest(plain(view / 'index.html')) and set(record['sets']) == set(pages),
            'changed review')
    result = {}
    for code, (setup, ballot, sha) in pending.items():
        entry = record['sets'][code]
        key_path = plain(private / (code + '-key.json'))
        require(entry['key'] == digest(key_path) and entry['page'] == digest(pages[code]), 'changed set')
        key = json.loads(key_path.read_text())
        require(all(key[k] == setup[k] for k in ('id', 'settings', 'order', 'viewing')) and
                set(key['tracks']) == TRACKS and
                {t['arm'] for t in key['tracks'].values()} == {'zero', 'dlss', 'fsr4', entry['candidate']},
                'different comparison setup')
        settings = setup['settings']
        for name in sorted(TRACKS):
            check_sequence(pages[code].parent / name, *settings['display'], settings['fps'],
                           settings['frames'], key['tracks'][name]['rgb_sha256'])
        result[code] = {'take': entry['label'], 'candidate': entry['candidate'],
                        'ballot': sha, 'choices': read_votes(key, ballot)}
    require(digest(proof) == receipt, 'review changed during verification')
    return {'review': receipt, 'commitment': record['commitment'], 'verification': record['verification'],
            'sets': result}


if __name__ == '__main__':
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('root', type=Path)
    parser.add_argument('--receipt', required=True)
    parser.add_argument('ballots', nargs='+', type=Path)
    args = parser.parse_args()
    os.umask(0o077)
    one_cpu()
    for item in [args.root, *args.ballots]:
        local(item)
    print(json.dumps(decode(args.root, args.receipt, args.ballots), indent=2))
