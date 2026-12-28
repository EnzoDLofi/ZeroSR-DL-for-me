"""Blind four-way motion review after a verified, immutable two-take comparison."""
import argparse
import json
import os
from pathlib import Path
import random
import secrets
import sys

from blind import identities
from compare import isolated, source_info
import holdout
from instrument import HERE, digest, require
from isolated import local, plain
from split import one_cpu

sys.path.insert(0, str(HERE.parent))
from clips import load_build, run_vendor, run_zero
from repeat import compare
from review import build_tracks


def sealed(a):
    # A verified result for both takes must exist before this tool touches
    # either source. Recompute the frozen trial integrity at both ends.
    proof = plain(a.results / 'verified.json')
    require(digest(proof) == a.verification, 'wrong completed-run receipt')
    report = json.loads(proof.read_text())
    opened = plain(a.results / 'opened.json')
    require(report['commitment'] == a.commitment and digest(opened) == report['opened_sha256'] and
            list(report['split_sha256']) == list(holdout.TESTS), 'partial or different run')
    plan = holdout.check(a.packet, a.commitment, holdout.audit(a.archive))
    expected = json.loads(opened.read_text())
    expected.pop('opened_utc')
    require(expected.pop('commitment') == a.commitment and expected == plan, 'wrong opening record')
    for label in holdout.TESTS:
        sha = holdout.verify_trial(a.archive, a.results / label, label, plan)
        require(report['split_sha256'][label] == sha, 'different split results')
    return plan


def providers(a, label, root, clip, build):
    # Recheck each updated adapter with the same provider on the archived
    # input. Keep the original, measured stream in the ballot even if the
    # repeat drifts. A drift must remain visible in the private receipt.
    reference = a.archive / f'replay-{label}'
    prior = json.loads(plain(reference / 'report.json').read_text())
    observations = {}
    for key in ('dlss', 'fsr4'):
        old = prior['arms'][key]
        library = getattr(a, key)
        out = root / key
        require(digest(plain(library)) == old['library']['binary_sha256'] and
                digest(plain(a.bin / key)) == build['bin_sha256'][key], 'provider changed')
        arm = run_vendor(a.bin, key, library, clip, a.archive / label, out, execute=isolated)
        require(all(arm.get(k) == old.get(k) for k in
                    ('gpu', 'settings', 'model', 'provider', 'camera', 'signals')),
                'different provider configuration')
        diff = compare(plain(reference / key / 'out.rgba'), plain(out / 'out.rgba'), clip)
        fields = ('pixels', 'changed', 'alpha_changed', 'rgb_mae', 'max_rgb', 'severe')
        observations[key] = {'worker': build['bin_sha256'][key], 'reference': old['rgba_sha256'],
                             'repeat': arm['rgba_sha256'], **dict(zip(fields, diff, strict=True))}
        (out / 'out.rgba').unlink()
    return observations


def rerender(a, name, label, clip, work):
    trial = plain(a.results / label / name / 'report.json')
    record = json.loads(trial.read_text())
    binary = plain(a.packet / name)
    require(digest(binary) == record['binary_sha256'], 'different controller')

    def execute(folder, args):
        return isolated(folder, [binary, *args[1:]])

    repeat = run_zero(a.packet, clip, a.archive / label, work, True, execute=execute)
    require(all(repeat[k] == record['candidate'][k] for k in
                ('provider', 'grid', 'sharp', 'temporal', 'recenter_option', 'verdict',
                 'locked_total', 'voted', 'rgba_sha256')), 'candidate failed to reproduce')
    logs = {'sha256': repeat['rgba_sha256']}
    for stage, folder in (('scored', trial.parent / 'zero'), ('review', work)):
        logs[stage] = {k: digest(plain(folder / (k + '.txt'))) for k in ('stdout', 'stderr')}
    return name, plain(work / 'out.rgba'), digest(trial), logs


def prepare(a):
    for folder in (a.results, a.packet, a.archive, a.output.parent):
        holdout.owner(folder)
    require(all(not a.output.is_relative_to(folder) for folder in (a.archive, a.results, a.packet)),
            'use a new review directory outside the inputs')
    plan = sealed(a)
    build = None
    if a.bin:
        for entry in (a.bin, a.dlss, a.fsr4):
            local(entry)
        build = load_build(a.bin)
    seed = secrets.randbits(128)
    rng = random.Random(seed)
    sets = [(k, n) for k in holdout.TESTS for n in plan['order']]
    rng.shuffle(sets)
    a.output.mkdir(mode=0o700)
    private, view = a.output / 'private', a.output / 'view'
    private.mkdir(mode=0o700)
    view.mkdir(mode=0o700)
    proof = {'commitment': a.commitment, 'verification': a.verification, 'seed': seed,
             'sets': {}, 'providers': {}, 'replays': {}}
    # Keep both the label and candidate identity out of page URLs.
    for label in holdout.TESTS:
        root = private / label
        root.mkdir(mode=0o700)
        proof['replays'][label] = {}
        setup, controls = identities(a.archive / f'replay-{label}', a.archive / f'{label}-witness.json')
        _, clip = source_info(a.archive / label)
        if build:
            proof['providers'][label] = providers(a, label, root, clip, build)
        for name in plan['order']:
            index = sets.index((label, name)) + 1
            dest = view / f'set-{index:02d}'
            entry = rerender(a, name, label, clip, root / name)
            proof['replays'][label][name] = entry[3]
            key = private / (dest.name + '-key.json')
            build_tracks(dest, rng.getrandbits(128), setup, [*controls, entry], key=key)
            proof['sets'][dest.name] = {'label': label, 'candidate': name, 'key': digest(key),
                                        'page': digest(dest / 'index.html')}
            entry[1].unlink()
    require(plan == sealed(a) and (not build or load_build(a.bin) == build),
            'archive, analysis or adapters changed')
    links = ''.join(f'<li><a href="set-{n:02d}/index.html">Set {n}</a></li>'
                    for n in range(1, len(sets) + 1))
    page = view / 'index.html'
    page.write_text('<!doctype html><html lang="en"><meta charset="utf-8">'
                    '<meta name="viewport" content="width=device-width, initial-scale=1">'
                    '<title>Motion review</title><style>body{color-scheme:dark;background:#101419;'
                    'color:#eaf0f2;font:17px/1.55 system-ui,sans-serif;margin:8vh auto;'
                    'padding:0 18px;max-width:42rem}a{color:#a7ebdd}li{margin:1rem 0}</style>'
                    '<main><h1>Motion review</h1><p>Each set has six pairs from the same moment. '
                    'Look for stable details and clean moving edges. Compare each side at normal speed. '
                    'Save your choices after each set. Review all sets before opening an answer key.</p>'
                    f'<ul>{links}</ul></main></html>\n')
    proof['index'] = digest(page)
    sha = holdout.write(private / 'receipt.json', proof)
    print('Verified review sets', len(sets), 'receipt', sha)
    if build:
        print('Provider repeats with RGB changes',
              sum(row['changed'] > 0 for take in proof['providers'].values() for row in take.values()))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for field in ('archive', 'packet', 'results', 'output'):
        parser.add_argument(field, type=Path)
    parser.add_argument('--commitment', required=True)
    parser.add_argument('--verification', required=True)
    for name in ('bin', 'dlss', 'fsr4'):
        parser.add_argument('--' + name, type=Path)
    args = parser.parse_args()
    require(sum(bool(p) for p in (args.bin, args.dlss, args.fsr4)) in (0, 3),
            'supply both providers and their worker directory, or none')
    os.umask(0o077)
    one_cpu()
    prepare(args)
