"""Validate and meter private GPU-resident replays of the public game pilot."""
from argparse import ArgumentParser
import os
from pathlib import Path
import resource

from compare import command, isolated
from delivery import read
from holdout import owner
from instrument import HERE, digest, require
from isolated import local, plain
from pilot_meter import check as check_pilot
from resident_build import stamps
from resident_meter import drive, energy, monitor, parse, quiet, wait_quiet
from resident_smoke import sync_options
from split import one_cpu

from clips import check_validation, run_zero
from paired_meter import ARMS, ORDER
from post_mode import usage
from run import save
from temporal_bounds import paired


def preflight(a):
    clip, expected, proof = check_pilot(a)
    owner(a.probe)
    path = plain(a.probe / 'build.json')
    require(digest(path) == a.build, 'incorrect resident build')
    build = read(path)
    require(proof['baseline'] == 'disabled' and not build['cpu_test'] and build['sources'] == stamps()
            and set(build['workers']) == set(ARMS) and
            build['original'] == {**{k: proof['workers'][k] for k in ARMS[1:]},
                                    'baseline': proof['workers']['zero']}, 'mismatched resident controls')
    for arm in ARMS:
        require(digest(plain(a.probe / arm)) == build['workers'][arm], 'changed resident binary')
    require([clip.iw, clip.ih, clip.ow, clip.oh, clip.frames, clip.fps] == [768, 432, 1152, 648, 24, 60],
            'different pilot dimensions')
    scripts = {k: digest(HERE / k) for k in ('resident.py', 'resident_meter.py', 'resident_smoke.py',
                                             'isolated.py', '../run.py', '../post_mode.py')}
    proof.update(build=a.build, probe=build['workers'], controller_scripts=scripts)
    return clip, expected, proof


def reference(a, clip, expected):
    result = {}
    path = a.output / 'reference'
    off = run_zero(a.baseline, clip, a.archive / 'pilot', path, True, execute=isolated)
    expected['baseline'] = off
    for arm in ARMS:
        item = expected[arm]
        if arm in ARMS[:2]:
            folder = path if arm == 'baseline' else a.public / 'pilot/trial/zero'
            enhanced = usage(folder / 'stderr.txt', arm == 'trial', 24)
            lines = plain(folder / 'stdout.txt').read_text().splitlines()
            control = [[int(s[2]), int(s[3]), int(len(s) == 8), int(s[5]) if len(s) == 8 else -1]
                       for s in (r.split() for r in lines)]
            require(len(control) == 24 and [r[0] for r in control] == item['verdict']
                    and [r[1] for r in control] == item['locked_total'], 'different control log')
            result[arm] = {'trace': control, 'enhanced': enhanced}
        else:
            result[arm] = {k: item[k] for k in ('gpu', 'provider', 'camera', 'signals')}
            result[arm]['settings'] = item.get('settings', [])
        result[arm]['rgba'] = item['rgba_sha256']
    plain(path / 'out.rgba').unlink()
    return result


def inspect(folder, arm, refs, settings, validated, rgba):
    lines = plain(folder / 'stdout.txt').read_text().splitlines()
    check_validation(lines, folder)
    if validated:
        log = plain(folder / 'stderr.txt').read_text(errors='replace')
        stack = log.partition('vkCreateDevice layer callstack')[2]
        require('VK_LAYER_KHRONOS_validation' in stack and 'libVkLayer_khronos_validation.so' in stack,
                'missing Vulkan validation layer')
    result = {'arm': arm, 'rgba': rgba, 'settings': list(settings), 'clocks': parse(lines, *settings)}
    ref = refs[arm]
    require(rgba == ref['rgba'], 'resident output differs from ordinary ' + arm)
    require([s[4:] for s in lines if s.startswith('gpu ')] == [refs['dlss']['gpu']], 'wrong device')
    if arm in ARMS[:2]:
        (mode, mask), = [list(map(int, s.split()[1:])) for s in lines if s.startswith('RZ_PROBE ')]
        trace = [list(map(int, s.split()[1:])) for s in lines if s.startswith('RZ_Z ')]
        require(mode == int(arm == 'trial') and 0 < mask < 1 << 24 and all(len(t) == 6 for t in trace) and
                [t[0] for t in trace] == list(range(24)) and
                [t[1:5] for t in trace] == ref['trace'] and trace[-1][5] == (ref['enhanced'] or 0),
                'different controller schedule')
        counts = [0] + [t[5] for t in trace]
        require(all(b-a in (0, 1) for a, b in zip(counts, counts[1:])), 'bad post-motion timeline')
        result.update(crop_mask=mask, enhancements=counts[1:])
    else:
        for field in ('provider', 'camera', 'signals'):
            require([s[len(field)+1:] for s in lines if s.startswith(field + ' ')] == [ref[field]],
                    'different vendor ' + field)
        require([s[9:] for s in lines if s.startswith('settings ')] == ref['settings'], 'different provider mode')
        if arm == 'fsr4':
            log = plain(folder / 'fsr4.log').read_text()
            require("selected_id=0xf5a5ca1f01001001 selected='4.1.1 Vulkan INT8'" in log and
                    '[shader-source] source=original version=4.1.1 model=int8' in log and
                    '[int8] shader patches=exact' in log and
                    'detailed_logging=disabled' in log, 'missing resident INT8 provider identity')
    if not validated:
        observed = read(folder / 'samples.json')
        result['power'] = energy(observed, result['clocks'], refs['dlss']['gpu'].split(' ', 3)[3])
    return result


def sequence(validation, shadow):
    if validation:
        return [(f'check-{arm}-{s}', arm, s) for arm in ARMS for s in
                ((0, 1) if arm in ARMS[:2] else (0,))]
    return [(f'{i}-{arm}', arm, int(shadow and arm in ARMS[:2])) for i, order in enumerate(ORDER) for arm in order]


def paired_cost(rows):
    def values(arm, key):
        return [key(r) for r in rows if r['arm'] == arm]

    measures = {'dispatch': lambda r: r['clocks']['settled']['median_us'],
                'elapsed': lambda r: r['clocks']['worker_seconds'],
                'shared_gpu': lambda r: r['power']['shared_gpu_mj_per_input']}
    result = {}
    for arm in ('baseline', 'dlss', 'fsr4'):
        result[arm] = {}
        for name, access in measures.items():
            base, test = values(arm, access), values('trial', access)
            result[arm][name] = paired(base, test) if min(base) > 0 else None
    return result


def audit(root, expected):
    index = plain(root / 'index.json')
    require(digest(index) == expected, 'incorrect resident result')
    proof = read(index)
    require(proof['complete'] and proof['attributed'] is False and
            all(sha == digest(plain(root / file)) for file, sha in proof['files'].items()),
            'different measurement records')
    data = read(root / 'study.json')
    checked = data['validation']
    require(quiet(read(root / 'idle.json')), 'no low-activity interval')
    require(proof['preflight'] == data['preflight'] and proof['validation'] == checked,
            'different experiment identity')
    rows = []
    for key, arm, shadow in sequence(checked, data['shadow']):
        if not checked:
            require(quiet(read(root / key / 'prior.json')), 'missing idle control')
        rows.append(inspect(root / key, arm, data['controls'], [data['warm'], data['cycles'], shadow],
                            checked, read(root / key / 'output.json')['rgba']))
    require(rows == proof['runs'] and (checked or proof['paired'] == paired_cost(rows)),
            'different dispatch observations')
    for name in ARMS[:2]:
        group = [r for r in rows if r['arm'] == name]
        require(all(r['crop_mask'] == group[0]['crop_mask'] and r['enhancements'] == group[0]['enhancements']
                    for r in group), 'different verifier decisions')
    return data


def experiment(a):
    checked = a.mode == 'validate'
    owner(a.output.parent)
    require(all(not a.output.is_relative_to(p) for p in (a.public, a.archive, a.probe, a.bin,
                                                           a.trial, a.baseline)), 'use a fresh output area')
    clip, expected, proof = preflight(a)
    if checked:
        local(a.validator)
        warm, cycles, shadow = 1, 2, False
    else:
        owner(a.validation)
        require(not a.output.is_relative_to(a.validation), 'preserve validation')
        gate = audit(a.validation, a.validated)
        require(gate['validation'] and gate['preflight'] == proof, 'different validation build')
        warm, cycles, shadow = a.warm, a.cycles, a.shadow
        require(1 <= warm <= 256 and 4 <= cycles <= 1024 and 1 <= a.idle <= 15, 'invalid run length')
    a.output.mkdir(mode=0o700)
    records = []
    with monitor() as sample:
        save(a.output / 'idle.json', wait_quiet(sample))
        refs = reference(a, clip, expected) if checked else gate['controls']
        study = {'validation': checked, 'preflight': proof, 'controls': refs,
                 'warm': warm, 'cycles': cycles, 'shadow': shadow}
        if checked:
            study['validator'] = digest(plain(a.validator / 'lib/libVkLayer_khronos_validation.so'))
        else:
            study.update(validated=a.validated, idle_seconds=a.idle)
        save(a.output / 'study.json', study)
        for key, arm, kind in sequence(checked, shadow):
            folder = a.output / key
            folder.mkdir()
            if not checked:
                save(folder / 'prior.json', wait_quiet(sample))
            source = a.archive / 'pilot'
            args = ([source, 'out.rgba', getattr(a, arm), 'all'] if arm in ARMS[2:] else
                    [source / 'in.rgba', source / 'ledger.txt', 'out.rgba', 'size=768x432', 'out=1152x648',
                     'temporal=1', 'grid=any', 'sharp=0.0', 'ms=17'])
            cmd = command(folder, [a.probe / arm, *args])
            if checked:
                i = cmd.index('--')
                cmd[i:i] = sync_options(a.validator)
            settings = (warm, cycles, kind)
            print('Starting', key, flush=True)
            readings = drive(cmd, folder, settings, read=None if checked else sample,
                             idle_seconds=0 if checked else a.idle)
            if readings:
                save(folder / 'samples.json', readings)
            picture = plain(folder / 'out.rgba')
            rgba = digest(picture)
            save(folder / 'output.json', {'rgba': rgba})
            row = inspect(folder, arm, refs, settings, checked, rgba)
            records.append(row)
            picture.unlink()
            print('Matched', key, rgba[:12], round(row['clocks']['worker_seconds'], 3), 's', flush=True)
    require(preflight(a)[2] == proof, 'changed pilot controls')
    files = {str(p.relative_to(a.output)): digest(p) for p in sorted(a.output.rglob('*'))
             if p.is_file() and p.suffix in ('.json', '.log', '.txt')}
    manifest = a.output / 'index.json'
    save(manifest, {'schema': 1, 'complete': True, 'files': files, 'validation': checked, 'attributed': False,
                    'preflight': proof, 'runs': records, 'paired': None if checked else paired_cost(records)})
    result = digest(manifest)
    audit(a.output, result)
    print('Verified resident', a.mode, result)


if __name__ == '__main__':
    parser = ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest='mode', required=True)
    modes.add_parser('idle', help='read-only check of recent GPU activity')
    for key in ('check', 'validate', 'run'):
        stage = modes.add_parser(key)
        for name in ('archive', 'public', 'trial', 'baseline', 'bin', 'dlss', 'fsr4', 'probe'):
            stage.add_argument(name, type=Path)
        stage.add_argument('--receipt', required=True)
        stage.add_argument('--build', required=True)
        if key != 'check':
            stage.add_argument('output', type=Path)
        if key == 'validate':
            stage.add_argument('--validator', type=Path, required=True)
        if key == 'run':
            stage.add_argument('--validation', type=Path, required=True)
            stage.add_argument('--validated', required=True)
            stage.add_argument('--shadow', action='store_true', help='reuse the exact calibrated verifier crop')
            stage.add_argument('--warm', type=int, default=64)
            stage.add_argument('--cycles', type=int, default=256)
            stage.add_argument('--idle', type=float, default=2.)
    verify = modes.add_parser('verify')
    verify.add_argument('output', type=Path)
    verify.add_argument('--index', required=True)
    args = parser.parse_args()
    os.umask(0o077)
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    one_cpu()
    if args.mode == 'verify':
        owner(args.output)
        audit(args.output, args.index)
        print('Verified resident output', args.index)
    elif args.mode == 'check':
        print('CPU preflight', preflight(args)[2]['build'])
    elif args.mode == 'idle':
        with monitor() as sample:
            events = wait_quiet(sample)
        last = events[-1]
        print('Low activity', last['gpu_name'], len(events), 'samples, peak GPU utilization',
              max(x['gpu_utilization_pct'] for x in events[-9:]), '%, registered graphics/compute',
              last['graphics_count'], last['compute_count'])
    else:
        experiment(args)
