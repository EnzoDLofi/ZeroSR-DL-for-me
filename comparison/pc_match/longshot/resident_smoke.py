"""Exercise the probe on synthetic images inside a CPU-only Vulkan namespace."""
from argparse import ArgumentParser
import os
from pathlib import Path
import subprocess
import sys

from holdout import owner
from instrument import HERE, digest, require
from isolated import local, namespace, plain
from resident_build import stamps
from resident_meter import drive, parse
from split import one_cpu

sys.path.insert(0, str(HERE.parent))
import numpy as np
from clips import Clip, check_validation, run_zero
from post_mode import usage
from run import save


def generate(path):
    path.mkdir()
    clip = Clip(288, 160, 432, 240, 24, 60, 'rgss')
    clip.write(path)
    lines = (path / 'source.txt').read_text().splitlines()
    (path / 'source.txt').write_text(lines[0].replace('ZERO_PC_1', 'ZERO_PC_2') + '\n' +
                                     ''.join(row + ' .1 200 1\n' for row in lines[1:]))
    yy, xx = np.indices((clip.ih, clip.iw), 'f')
    with (path / 'in.rgba').open('xb') as out:
        for t in range(clip.frames):
            jx, jy = clip.offset(t)
            x, y = xx-jx, yy-jy
            pixels = np.full((clip.ih, clip.iw, 4), 255, 'u1')
            pixels[..., 0] = 127 + 95*np.sin(x*.75)
            pixels[..., 1] = 127 + 100*np.sin((x+y)*.45)
            pixels[..., 2] = 127 + 89*np.sin(y*.99)
            pixels[(x >= 42+t*2) & (x < 78+t*2) & (y > 36) & (y < 90)] = [95, 11, 27, 255]
            pixels.tofile(out)
    for name in ('depth.r32f', 'motion.rg16f'):
        (path / name).write_bytes(bytes(clip.ih * clip.iw * clip.frames * 4))
    return clip


def sync_options(validator):
    result = []
    if validator:
        for relative in ('lib/libVkLayer_khronos_validation.so',
                         'share/vulkan/explicit_layer.d/VkLayer_khronos_validation.json'):
            result += ['--ro-bind', plain(validator / relative), '/validator/' + relative]
        for key, value in [('VK_LAYER_PATH', '/validator/share/vulkan/explicit_layer.d'),
                           ('LD_LIBRARY_PATH', '/validator/lib'), ('VK_INSTANCE_LAYERS', 'VK_LAYER_KHRONOS_validation'),
                           ('VK_LAYER_VALIDATE_SYNC', '1'), ('VK_LOADER_DEBUG', 'layer')]:
            result += ['--setenv', key, value]
    return result


def cpu_command(path, source, program, options, validator):
    env = {'PATH': '/usr/bin', 'HOME': '/private', 'XDG_RUNTIME_DIR': '/private/runtime',
           'LP_NUM_THREADS': '1', 'MESA_SHADER_CACHE_DISABLE': 'true',
           'VK_DRIVER_FILES': '/usr/share/vulkan/icd.d/lvp_icd.json'}
    cmd = ['/usr/bin/bwrap', *namespace(False)]
    for key, value in env.items():
        cmd.extend(['--setenv', key, value])
    cmd += sync_options(validator)
    if program.name == 'cpu-test':
        cmd += ['--ro-bind', source, '/input']
        args = ['/input', 'out.rgba', '/worker', 'all']
    else:
        for name in ('in.rgba', 'ledger.txt'):
            cmd += ['--ro-bind', plain(source / name), '/input/' + name]
        args = ['/input/in.rgba', '/input/ledger.txt', 'out.rgba', *options]
    return [*cmd, '--ro-bind', plain(program), '/worker', '--bind', path, '/out', '--chdir', '/out',
            '--', '/worker', *args]


def launch(path, source, worker, options, shadow=None, validator=None):
    path.mkdir()
    command = cpu_command(path, source, worker, options, validator)
    if shadow is None:
        with (path / 'stdout.txt').open('xb') as output, (path / 'stderr.txt').open('xb') as err:
            subprocess.run(command, stdin=subprocess.DEVNULL, cwd=path, env={'PATH': '/usr/bin'}, stdout=output,
                           stderr=err, timeout=480, check=True)
    else:
        drive(command, path, (1, 2, shadow))
    lines = (path / 'stdout.txt').read_text().splitlines()
    check_validation(lines, path)
    if validator:
        stack = (path / 'stderr.txt').read_text().partition('vkCreateDevice layer callstack')[2]
        require('VK_LAYER_KHRONOS_validation' in stack and 'libVkLayer_khronos_validation.so' in stack,
                'missing validation layer')
    if shadow is not None:
        parse(lines, 1, 2, shadow)
        require(any(s.startswith('gpu ') and 'llvmpipe' in s for s in lines) and
                [s for s in lines if s.startswith('RESIDENT ')] ==
                ['RESIDENT ' + t for t in ('READY', 'BUSY', 'DONE')] and
                lines.count('RZ_SNAPSHOTS 3') == 1 and len([s for s in lines if s.startswith('RZ_T ')]) == 120,
                'failed software replay')
    return lines


def run(a):
    from delivery import read
    owner(a.output.parent)
    proof = read(a.probe / 'build.json')
    require(proof['cpu_test'] and proof['sources'] == stamps() and
            all(digest(plain(a.probe / k)) == v for k, v in proof['workers'].items()),
            'wrong software profile')
    for name in ('baseline', 'trial'):
        require(digest(plain(getattr(a, name) / 'zero')) == proof['original'][name], 'different worker')
    a.output.mkdir()
    source = a.output / 'in'
    clip = generate(source)
    folder = a.output / 'clear'
    launch(folder, source, a.probe / 'cpu-test', [], 0, a.validator)
    image = np.memmap(folder / 'out.rgba', 'u1', 'r', shape=(24, 240, 432, 4))
    for i in range(24):
        require(np.all(image[i] == [255*(i%2), 255*(i == 0), 0, 255]), 'wrong fixture output')
    print('CPU Vulkan fixture passed', flush=True)
    tests = {}
    for key in ('baseline', 'trial'):
        path = a.output / key
        options = []

        def execute(directory, args):
            options.extend(args[4:])
            return launch(directory, source, args[0], options)

        original = run_zero(getattr(a, key), clip, source, path, True, execute=execute)
        enhanced = usage(path / 'stderr.txt', key == 'trial', 24)
        tests[key] = {'rgba': original['rgba_sha256'], 'enhanced': enhanced, 'locked': original['locked_total'][-1]}
        for shadow in (0, 1):
            dest = a.output / f'{key}-{shadow}'
            lines = launch(dest, source, a.probe / key, options, shadow, a.validator)
            samples = [list(map(int, r.split()[1:])) for r in lines if r.startswith('RZ_Z ')]
            require([r[0] for r in samples] == list(range(24)) and
                    [r[1] for r in samples] == original['verdict'] and
                    [r[2] for r in samples] == original['locked_total'] and
                    sum(r[3] for r in samples) == original['voted'] and samples[-1][-1] == (enhanced or 0)
                    and digest(dest / 'out.rgba') == original['rgba_sha256'], 'worker mismatch')
            mask, = [int(s.split()[-1]) for s in lines if s.startswith('RZ_PROBE ')]
            require(mask and tests[key].setdefault('probe_mask', mask) == mask, 'detector was not exercised')
            print('CPU Vulkan worker passed', key, shadow, tests[key], flush=True)
    save(a.output / 'smoke.json', {'software_driver_only': True, 'validation': bool(a.validator), 'tests': tests})


if __name__ == '__main__':
    parser = ArgumentParser(description=__doc__)
    for name in ('probe', 'trial', 'baseline', 'output'):
        parser.add_argument(name, type=Path)
    parser.add_argument('--validator', type=Path)
    args = parser.parse_args()
    os.umask(0o077)
    one_cpu()
    for p in (args.probe, args.trial, args.baseline, args.output.parent):
        local(p)
    run(args)
