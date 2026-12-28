"""Isolate display motion, input motion and depth effects in a diagnostic-only Cycles replay."""
from argparse import ArgumentParser, Namespace
from contextlib import ExitStack
import hashlib
import json
import os
from pathlib import Path
import resource
import subprocess
import tempfile

from compare import command, isolated
from diagnostic_build import build
from engine_split import CASES, checked, one_cpu, read_case, restore, run_zero, verify
from instrument import HERE, digest, require
from isolated import local, plain
from measure import measure
from post_mode import usage
from qualification_report import verify as verify_public
from repeat import compare
from split import measure as contrast
from summarize import write_table


MODES = {'off': 0, 'dormant': 64, 'motion': 1, 'flat': 35, 'm4': 65, 'm4-fract': 193, 'donors': 257,
         'm4-donors': 321, 'sampling': 449, 'quarter': 513, 'half': 1025, 'whole': 1537,
         'block2': 2049, 'block4': 4097, 'block8': 6145,
         'block2-quarter': 2561, 'block4-quarter': 4609, 'block8-quarter': 6657,
         'depth': 2, 'both': 3, 'render': 5, 'render-depth': 7, 'opposite': 9, 'zero-motion': 17}
GATES = ('speed', 'enter', 'base-speed', 'settled', 'mismatch', 'features', 'current-flow',
         'enter-donors', 'enter-sampling', 'deflicker', 'constant-donors', 'constant-flow', 'prior-flow')
MODES.update({name: (k << 13) | 1 for k, name in enumerate(GATES, 1)})
POST = ('estimated-constant', 'estimated-nearest', 'estimated-clamp', 'estimated-trust', 'estimated-donors')
MODES.update({name: k << 13 for k, name in enumerate(POST, 14)})


def channels(mode):
    n = MODES[mode]
    enabled = [n & 1 and not n & (4 | 16), n & 4, n & 2 and not n & 32]
    return [f for f, active in zip(('flow.bin', 'motion.rg16f', 'depth.r32f'), enabled, strict=True)
            if active]


def launch(worker, folder, args, source, mode, validate=False):
    """Keep the ordinary Zero mount allowlist intact. Only a scratch probe gets extra files."""
    require(worker.name == 'probe' and args[0].name == 'zero' and
            args[1:3] == [source / 'in.rgba', source / 'ledger.txt'], 'wrong diagnostic worker or source')
    folder.mkdir(mode=0o700)
    cmd = command(folder, [worker, *args[1:]])
    extra = ['--setenv', 'DIAGNOSTIC_SIGNALS', str(MODES[mode])]
    if validate:
        if isinstance(validate, Path):
            for relative in ('lib/libVkLayer_khronos_validation.so',
                             'share/vulkan/explicit_layer.d/VkLayer_khronos_validation.json'):
                extra += ['--ro-bind', plain(validate / relative), '/validator/' + relative]
            extra += ['--setenv', 'VK_LAYER_PATH', '/validator/share/vulkan/explicit_layer.d',
                      '--setenv', 'LD_LIBRARY_PATH', '/validator/lib']
        for key, value in (('VK_INSTANCE_LAYERS', 'VK_LAYER_KHRONOS_validation'),
                           ('VK_LAYER_VALIDATE_SYNC', '1'), ('VK_LOADER_DEBUG', 'layer')):
            extra += ['--setenv', key, value]
    for name in channels(mode):
        extra += ['--ro-bind', plain(source / name), '/probe/' + name]
    i = cmd.index('--')
    cmd[i:i] = extra
    with (folder / 'stdout.txt').open('xb') as stdout, (folder / 'stderr.txt').open('xb') as stderr:
        subprocess.run(cmd, cwd=folder, env={'PATH': '/usr/bin'}, stdout=stdout, stderr=stderr,
                       stdin=subprocess.DEVNULL, timeout=120, check=True)
    if validate:
        stack = (folder / 'stderr.txt').read_text().partition('vkCreateDevice layer callstack')[2]
        require('VK_LAYER_KHRONOS_validation' in stack and 'libVkLayer_khronos_validation.so' in stack,
                'diagnostic validation layer absent')
    return (folder / 'stdout.txt').read_text().splitlines()


def replay(pair, source, dest, clip, expected, mode, validate=False):
    def execute(folder, args):
        if mode == 'control':
            return isolated(folder, [pair / 'control', *args[1:]])
        return launch(pair / 'probe', folder, args, source, mode, validate)

    arm = run_zero(pair, clip, source, dest, True, execute=execute)
    require(all(arm[k] == expected[k] for k in ('locked_total', 'voted', 'verdict', 'grid', 'temporal', 'sharp')),
            'diagnostic changed lock or delivery')
    log = dest / 'stderr.txt'
    if mode == 'control':
        require('diagnostic_signals' not in log.read_text(), 'probe in control')
    else:
        require(f'diagnostic_signals={MODES[mode]} frames={clip.frames}' in log.read_text().splitlines(),
                'unconfirmed signals or frame count')
    require(usage(log, True, clip.frames) == 14, 'unexpected enhanced sources')
    return arm['rgba_sha256']


def unpack(archive, public, name, folder):
    case = CASES[name]
    capture = json.loads((HERE.parent / 'evidence/turbine/provenance.json').read_text())['captures'][name]
    control = plain(archive / 'turbine-base' / name / 'report.json')
    data = json.loads((public / 'engine-trial' / name / 'report.json').read_text())
    setup = Namespace(**case.settings(), cycles=archive / 'cycles-v2' / name)
    setup.engine = read_case(setup)
    require(setup.engine == data['engine'] == capture['engine'] and
            data['previous_report_sha256'] == digest(control) == capture['report_sha256'] and
            data['reference'] == setup.engine['reference'], 'different Cycles shot or reference')
    clip = case.clip('rgss')
    restore(setup, clip, folder, True)
    require(clip.inspect(folder) == data['sources']['rgss'][0]['files'] == capture['sources']['rgss'][0]['files'],
            'mismatched renderer inputs')
    return clip, data, json.loads(control.read_text())


CORE = ('motion', 'both', 'depth', 'render', 'render-depth', 'm4', 'm4-fract', 'donors',
        'sampling', 'block2-quarter', 'block8-quarter', 'current-flow', 'constant-flow',
        'prior-flow', 'estimated-constant', 'estimated-nearest', 'estimated-donors')
QUALITY = ('psnr', 'flicker', 'severe_ppm', 'lost_fraction', 'detail', 'matched_luma_rmse', 'linear_rmse',
           'bright_error', 'dark_error')


def prefix(image, clip):
    h = hashlib.sha256()
    with image.open('rb') as stream:
        for _ in range(clip.frames - 14):
            buf = stream.read(clip.ow * clip.oh * 4)
            require(len(buf) == clip.ow * clip.oh * 4, 'short startup')
            h.update(buf)
    return h.hexdigest()


def controls(arms, moving):
    require(arms['control'] == arms['off'], 'off control did not reproduce the original shader')
    require(arms['motion'] == arms['flat'], 'flat depth changed motion-only output')
    if moving:
        require(len({arms[k] for k in ('off', 'motion', 'zero-motion', 'opposite', 'render',
                                       'depth', 'both', 'render-depth')}) == 8, 'missing signal sensitivity')


def write(path, data):
    with path.open('x') as output:
        json.dump(data, output, indent=2, allow_nan=False)
        output.write('\n')
    return digest(path)


def scene(a, name, pair, provenance):
    destination = a.output / name
    destination.mkdir()
    metrics = plain(a.bin / 'metrics')
    record = {'sha256': {}, 'sources': {}, 'geometry': {}, 'validation': {}}
    scores, arms = {}, record['sha256']
    with tempfile.TemporaryDirectory() as tmp, ExitStack() as stack:
        source = Path(tmp)
        clip, data, previous = unpack(a.archive, a.public, name, source)
        original = data['results']['zero-accum']
        expected, = original['segments']
        require(data['build']['bin_sha256']['zero'] == provenance['control'] and
                data['build']['bin_sha256']['metrics'] == digest(metrics), 'different worker or scorer')
        record.update(reference=data['reference'], inputs=data['sources']['rgss'][0]['files'],
                      previous=data['previous_report_sha256'])
        images = {}
        for mode in ['control', *MODES]:
            root = source / mode
            sha = replay(pair, source, root, clip, expected, mode)
            image = root / 'out.rgba'
            arms[mode] = sha
            require(sha == digest(image), 'changed output')
            if mode == 'control':
                require(sha == original['sha256'] == expected['rgba_sha256'], 'changed nominated pixels')
                record['prefix'] = prefix(image, clip)
            require(prefix(image, clip) == record['prefix'], 'changed first ten frames')
            record['sources'][mode] = [] if mode == 'control' else channels(mode)
            if mode == 'off':
                require(sha == arms['control'], 'different off control')
            if mode == 'dormant':
                diff = compare(source / 'off/out.rgba', image, clip)
                record['dormant'] = diff
                require(diff[1] <= 100 and not diff[2] and diff[4] <= 1,
                        f'excess drift in inactive modified shader {diff}')
            if mode == 'flat':
                require(sha == arms['motion'], 'flat depth changed motion')
            score = measure(metrics, source, image, clip, 12, destination / (mode+'.jsonl'))['settled']
            scores[mode] = score
            if mode == 'control':
                require(score == original['settled'], 'different settled metric or mask')
            print(name, mode, *(f'{score[k]:.6g}' for k in QUALITY[:5]), flush=True)
            if mode in CORE or mode == 'off':
                images['zero' if mode == 'off' else mode] = image
            else:
                image.unlink()
        controls(arms, name != 'turbine-still')
        if name == 'turbine-pan':
            for mode in ('off', 'both', 'render-depth'):
                root = source / ('validate-' + mode)
                sha = replay(pair, source, root, clip, expected, mode, validate=a.validator or True)
                require(sha == arms[mode], 'different validated pixels')
                record['validation'][mode] = sha
                (root / 'out.rgba').unlink()
        base = a.archive / 'turbine-base' / name

        def stream(tag):
            info = previous['results'][tag]
            return stack.enter_context(checked(base / (tag+'.rgba'), source / (tag+'.rgba'), info['sha256'],
                                                info.get('packed_sha256')))

        center = stream('zero-center')
        for key in ('dlss', 'fsr4'):
            tag = key + '-rgss'
            images[key] = stream(tag)
            arms[key] = previous['results'][tag]['sha256']
            scores[key] = previous['results'][tag]['settled']
        reference, groups = verify(source, clip, images)
        calibration = {key: {'rgba_sha256': arms['off' if key == 'zero' else key]} for key in images}
        result = contrast(destination, source, center, images, reference, calibration, record['previous'],
                          cycles=True, minimum=True)
        require(all(entry['exact']['matched'] for entry in result['arms'].values()),
                'unavailable common contrast fit')
        for key in ('reference', 'inputs'):
            require(all(digest(source / file) == value for file, value in record[key].items()),
                    'source files changed')
        record['geometry'] = groups
        record['contrast'] = result
        record['quality'] = scores
    return record


def tables(root, results):
    def entries():
        for name, record in results.items():
            for arm, row in record['quality'].items():
                yield name, arm, row

    write_table(root / 'quality.csv', ['scene', 'arm', 'class', *QUALITY],
                ([name, arm, label, *(item[k] for k in QUALITY)]
                 for name, arm, row in entries() for label, item in {'all': row, **row['classes']}.items()))
    write_table(root / 'trail.csv', ['scene', 'arm', 'age', 'pixels', 'directed_error', 'old_color_fraction'],
                ([name, arm, t['age'], t['pixels'], t['directed_error'], t['old_color_fraction']]
                 for name, arm, row in entries() for t in row['trail']))

    def rows():
        for name, record in results.items():
            for k, stats in record['contrast']['arms'].items():
                arm = 'off' if k == 'zero' else k
                for fit, row in stats.items():
                    late = row.get('late', {})
                    yield [name, arm, fit, *(late.get(key) for key in ('n', 'gradient', 'change', 'over16_ppm')),
                           row.get('trajectory', {}).get('four_rms')]

    write_table(root / 'motion.csv', ['scene', 'arm', 'fit', 'pairs', 'gradient', 'change', 'over16_ppm',
                                      'four_rms'], rows())
    fields = ('n', 'mae', 'over16_ppm', 'residual', 'residual16_ppm')
    write_table(root / 'geometry.csv', ['scene', 'arm', 'mask', *fields],
                ([name, 'off' if k == 'zero' else k, mask, *(row.get(f) for f in fields)]
                 for name, record in results.items() for k, masks in record['geometry'].items()
                 for mask, row in masks.items()))
    return {name: digest(root / name) for name in ('quality.csv', 'trail.csv', 'motion.csv', 'geometry.csv')}


def run(a):
    one_cpu()
    os.umask(0o077)
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    for path in (a.public, a.archive, a.bin, a.output.parent):
        local(path)
        require(path == path.resolve(), 'direct local paths required')
    for protected in (a.public, a.src, a.chain, a.bin, HERE.parent):
        require(not a.output.is_relative_to(protected), 'use independent scratch space')
    require(a.output.parent.stat().st_uid == os.getuid() and not a.output.parent.stat().st_mode & 0o077,
            'private output parent required')
    verify_public(a.public, a.receipt)
    trial = json.loads((a.public / 'checks.json').read_text())['candidate']
    require(trial['post_motion'], 'a post-motion comparison worker is required')
    expected = trial['workers']['zero']
    require(digest(plain(a.bin / 'zero')) == expected, 'wrong qualified worker')
    a.output.mkdir(mode=0o700)
    pair = a.output / 'workers'
    provenance = build(a.src, a.chain, a.tools, pair, expected)
    record = {'schema': 1, 'public_receipt': a.receipt, 'provenance': provenance,
              'program': digest(Path(__file__)), 'modes': MODES, 'cases': {}, 'controls': {},
              'validation': {}, 'metrics': digest(a.bin / 'metrics')}
    if a.validator:
        record['layer'] = digest(plain(a.validator / 'lib/libVkLayer_khronos_validation.so'))
    results = {}
    for name in ('turbine-walk', 'turbine-pan', 'turbine-still'):
        row = results[name] = scene(a, name, pair, provenance)
        record['cases'][name] = write(a.output / name / 'result.json', row)
        record['controls'][name] = {'sha256': row['sha256'], 'startup': row['prefix'],
                                    'dormant': row['dormant']}
        if row['validation']:
            record['validation'][name] = row['validation']
        print('Verified', name, record['cases'][name], flush=True)
    require(provenance['control'] == digest(pair / 'control') == digest(a.bin / 'zero') and
            provenance['worker'] == digest(pair / 'probe') and digest(Path(__file__)) == record['program'],
            'changed comparison worker')
    verify_public(a.public, a.receipt)
    record['tables'] = tables(a.output, results)
    print('Verified substitution study', write(a.output / 'index.json', record))


if __name__ == '__main__':
    parser = ArgumentParser(description=__doc__)
    for item in ('archive', 'public', 'output'):
        parser.add_argument(item, type=Path)
    for item in ('bin', 'src', 'chain', 'tools'):
        parser.add_argument('--' + item, type=Path, required=True)
    parser.add_argument('--validator', type=Path, help='private validation layer usr directory')
    parser.add_argument('--receipt', required=True)
    run(parser.parse_args())
