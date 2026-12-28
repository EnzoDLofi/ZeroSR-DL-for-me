"""Cross-check the public pilot's overlap statistic against renderer truth."""
from argparse import ArgumentParser, Namespace
from contextlib import ExitStack
import json
import os
from pathlib import Path
import tempfile

from engine_split import ARMS, CASES, checked, isolated, one_cpu, read_case, restore, run_zero
from instrument import HERE, digest, require
from isolated import local, plain
from motion_suite import recheck
from pilot_tail import collect, report_votes


def run(a):
    one_cpu()
    os.umask(0o077)
    for path in (a.archive, a.profile, a.binary, a.output.parent):
        local(path)
    report = plain(a.profile / 'split.json')
    data = json.loads(report.read_text())
    cohort = data['minimum']
    scene = data['scene']
    case = CASES[scene]
    capture = json.loads((HERE.parent / 'evidence/turbine/provenance.json').read_text())['captures'][scene]
    base = a.archive / 'turbine-base' / scene
    archive = plain(base / 'report.json')
    old = json.loads(archive.read_text())['results']
    setup = Namespace(**case.settings(), cycles=a.archive / 'cycles-v2' / scene)
    setup.engine = read_case(setup)
    ident = digest(plain(a.binary))
    require(cohort['inputs']['trial']['binary_sha256'] == ident and
            capture['report_sha256'] == digest(archive) == cohort['receipt_sha256'] and
            setup.engine == capture['engine'] and cohort['truth'] == capture['reference']['truth.rgba'],
            'different Cycles trial or reference')
    recheck(a.profile / 'minimum', cohort, True)
    clip = case.clip('rgss')
    a.output.mkdir()
    with tempfile.TemporaryDirectory() as temp, ExitStack() as stack:
        folder = Path(temp)
        restore(setup, clip, folder, True)
        require(clip.inspect(folder) == capture['sources']['rgss'][0]['files'], 'different renderer inputs')
        images = {}
        for name, tag in {**ARMS, 'center': 'zero-center'}.items():
            entry = old[tag]
            images[name] = stack.enter_context(checked(base / (tag+'.rgba'), folder / (tag+'.rgba'),
                                                        entry['sha256'], entry.get('packed_sha256')))

        def execute(output, args):
            return isolated(output, [a.binary, *args[1:]])

        if a.retained:
            images['trial'] = plain(a.profile / 'trial/out.rgba')
        else:
            trial = run_zero(a.binary.parent, clip, folder, folder / 'trial', True, execute=execute)
            require(trial['locked_total'][-1] == cohort['inputs']['trial']['locked'], 'different locks')
            images['trial'] = plain(folder / 'trial/out.rgba')
        require(all(digest(images[k]) == cohort['inputs'][k]['rgba_sha256'] for k in (*ARMS, 'trial')),
                'different Cycles outputs')
        field = None
        if a.field:
            from field import replay
            field = replay(folder, clip, a.binary, cohort['inputs']['trial'], stack)
        totals = collect(folder, images, clip, cohort, a.profile / 'minimum', cycles=True, field=field)
        flow = field.summary() if field else None
    require(digest(a.binary) == ident, 'changed worker')
    report_votes(totals, a.output, {'trial': ident, 'profile': digest(report), 'truth': cohort['truth'],
                                   'scene': scene, 'adapter': digest(Path(__file__)), 'flow': flow})


if __name__ == '__main__':
    parser = ArgumentParser(description=__doc__)
    for key in ('archive', 'profile', 'binary', 'output'):
        parser.add_argument(key, type=Path)
    parser.add_argument('--retained', action='store_true', help='check retained pixels using CPU only')
    parser.add_argument('--field', action='store_true', help='run a fresh isolated flow readback')
    run(parser.parse_args())
