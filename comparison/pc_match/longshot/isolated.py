"""Run a local probe or a single headless take in a new, offline bubblewrap sandbox.

The default check never opens GPU devices or starts the builder. A take keeps
Longshot's own developer launch path and strict sandbox enabled.
"""
import argparse
import json
import os
import resource
import shutil
import subprocess
from pathlib import Path

from instrument import HERE, digest, require
from relink import ORIGINAL, STATE, VERSION, check

BUILDER = 'c61e82ff4ad7b06f6f6bf94c65e12190b5d49a0656dabc06d3205341b803047d'
RUNTIME = 'ngx/libnvidia-ngx-dlss.so.310.9.16'
SDL = 'libSDL2-2.0.so.0'
PIN = {
    RUNTIME: '30982c937afed85c96b8d313323de9a650a2eec6de1bb0f714b21750f4ce98f6',
    SDL: '3523a23d2c0970e2ef3db15036c29e5d19ce9031f1900f54195587e6671e2d03',
}
DIAGNOSTIC = {
    'longshot-game': 'cb2c1107337855ee751479939971f45e2e673e0724a5b6dda5de418431b54b21',
    'longshot_vk.so': '49a700aafb87f6091a1cfff51f332d1a62b526325e1b2d872009602b02bb4938',
}


def plain(path):
    require(path == path.resolve() and path.is_file() and path.stat().st_uid == os.getuid(),
            'expected a local, owner-controlled regular file')
    return path


def local(path):
    # No read from a network share. The matching installed material uses local btrfs.
    require(path.is_relative_to(Path.home().resolve()), 'expected a file under the local home')
    mounted = subprocess.check_output(['findmnt', '-n', '-o', 'FSTYPE', '-T', path], text=True).strip()
    require(mounted in ('btrfs', 'ext4', 'xfs'), 'expected local storage')


def audit(original, tools, builder):
    for path in (original, tools, builder):
        local(path)
        require(path == path.resolve(), 'symlinks are not supported')
    require(digest(plain(builder)) == BUILDER, 'different builder release')
    record = json.loads(plain(tools / 'build.json').read_text())
    require(record['version'] == VERSION and record['state'] == STATE and
            set(record['artifacts']) == set(DIAGNOSTIC), 'different diagnostic release')
    for name, expected in DIAGNOSTIC.items():
        require(expected == record['artifacts'][name]['diagnostic'] == digest(plain(tools / name)),
                'diagnostic hash mismatch')
    meta = json.loads(plain(original / 'longshot_build.json').read_text())
    require(meta['builder'] == VERSION and meta['upscalers'] == ['dlss'], 'different game build')
    files = meta['files']
    data = original / 'data'
    require(data.is_dir() and data.resolve() == data, 'wrong data folder')
    selected = set()
    for f in data.rglob('*'):
        require(not f.is_symlink() and (f.is_dir() or f.is_file()), 'unexpected content entry')
        if f.is_file():
            selected.add(str(f.relative_to(original)))
    require(selected == {p for p in files if p.startswith('data/')} and
            {'data/image.bin', 'data/longshot_romfs.idx'} <= selected, 'unexpected content tree')
    for name, expected in {**ORIGINAL, **PIN}.items():
        require(files[name]['sha256'] == expected, 'original manifest mismatch')
    for name, info in files.items():
        path = original / name
        check(path, original, info['stat'])
        require(digest(plain(path)) == info['sha256'], 'original file hash mismatch')
    nup = Path(meta['game']['nup'])
    require(nup.suffix.lower() == '.nup', 'expected installed owner content')
    local(nup)
    plain(nup)
    return nup, len(files)


def seed(previous, cache):
    # Cache only pipelines produced by the very same isolated test, never
    # game data, profiles or shader settings from a normal installation.
    if previous is None:
        return {}
    local(previous)
    outer = json.loads(plain(previous / 'outer.json').read_text())
    inner = json.loads(plain(previous / 'cache/isolated.json').read_text())
    require(outer['mode'] == inner['mode'] == 'take' and outer['source_unchanged'] and
            outer['runtime'] == PIN[RUNTIME] and outer['diagnostic'] == DIAGNOSTIC and
            outer['net_namespace'] != inner['network'] and inner['code'] == 0 and
            inner['reason'] in ('deadline', 'captured') and inner['content_read_only'] and
            inner['active_runtime'] and inner['graceful'], 'unverified previous take')
    receipt = {}
    source = previous / 'cache'
    files = sorted(source.glob('longshot_vk_pipelines_play_*.bin'))
    require(1 <= len(files) <= 32 and
            all(p.stem.rsplit('_', 1)[-1].isdigit() for p in files), 'no isolated pipeline cache')
    files.append(source / 'longshot_vk_pipelines.stamp')
    require(sum(plain(p).stat().st_size for p in files) < 256 << 20, 'cache too large')
    for path in files:
        content = digest(path)
        clone = cache / path.name
        require(not clone.exists(), 'nonempty cache')
        subprocess.run(['/usr/bin/cp', '--reflink=always', '--', path, clone], check=True)
        require(clone.stat().st_ino != path.stat().st_ino and digest(clone) == content,
                'pipeline cache clone failed')
        receipt[path.name] = content
    return receipt


def inside_env(args, jobs):
    env = {
        'LANG': 'C.UTF-8', 'PATH': '/usr/bin', 'HOME': '/private', 'TMPDIR': '/tmp',
        'XDG_DATA_HOME': '/private/data', 'XDG_CONFIG_HOME': '/private/config',
        'XDG_CACHE_HOME': '/game/cache/xdg', 'XDG_RUNTIME_DIR': '/private/runtime',
        'VK_DRIVER_FILES': '/usr/share/vulkan/icd.d/nvidia_icd.json', 'LD_LIBRARY_PATH': '/game',
        'HOS_HEADLESS': '1', 'HOS_AUDIO': '0', 'HOS_AUDIO_SOURCE': '0',
        'SDL_AUDIODRIVER': 'dummy', 'SDL_VIDEODRIVER': 'dummy',
        'HOS_SANDBOX': 'strict', 'HOS_CONTROL': '/private/runtime/control.sock',
        'LONGSHOT_PROFILE': '/private/profile',
        'LONGSHOT_CACHE': '/game/cache/builder', 'LONGSHOT_STORE': '/game/cache/store',
        'LONGSHOT_SHADER_STORE': '/game/cache/shaders', 'RX_VK_DRS': '0', 'RX_VK_DLSS': '1',
        'RX_VK_DLSS_LOG': '1', 'RX_VK_DLSS_PRESET': '0', 'RX_VK_REACTIVE': '0', 'RX_VK_DLSS_FG': '0',
        'RX_VK_FRAMEGEN': '0', 'RX_VK_REFLEX': '-', 'VK_LOADER_DEBUG': 'error,warn',
        'RX_VK_PRECOMPILE': '0', 'RX_VK_GPU_CLOCK': '0', 'CUDA_CACHE_DISABLE': '1',
        'RX_VK_AUTO_PRESET': '0', 'HOS_RES_SCALE': '0.66666667', 'RX_VK_PIPE_SKIP': '0',
        'RX_VK_FSR4': '0', 'RX_VK_FSR': '0', 'ZERO_LS_PATTERN': args.pattern,
        'ZERO_LS_FRAMES': str(args.frames), 'ZERO_LS_SKIP': str(args.skip),
        'ZERO_LS_CAPTURE': '/game/cache/capture', 'LP_NUM_THREADS': str(jobs),
        'OMP_NUM_THREADS': str(jobs),
    }
    if args.new_game:
        # Test input for the blank, disposable profile. Only the dedicated
        # headless game process receives these presses.
        env['HOS_INPUT_FRAME_CLOCK'] = '1'
        env['HOS_INPUT_EXCLUSIVE'] = '1'
        # Story opening begins after the intro and file screen. Use the
        # normal skip/confirm buttons, leaving subsequent gameplay untouched.
        events = [f'{t}:A/150' for t in range(8, 16)]
        if args.skip_story:
            events.extend(('16:PLUS/150', '17:A/150', '18:A/150'))
        env['HOS_INPUT_SCRIPT'] = ','.join(events)
    settings = {'output_res': '1152x648', 'dlss': '1', 'resolution': '3',
                'frame_generation': '0', 'dlss5': '0'}
    env['LONGSHOT_SET'] = ','.join('system/graphics:' + k + '=' + v for k, v in settings.items())
    return env


def namespace(gpu):
    # No host display, user bus, session directory, user cache, installation,
    # writable save/config file or launcher profile enters the namespace.
    spec = ['--unshare-user', '--unshare-all', '--new-session', '--die-with-parent', '--disable-userns',
            '--clearenv', '--cap-drop', 'ALL', '--ro-bind', '/usr', '/usr',
            '--symlink', 'usr/bin', '/bin', '--symlink', 'usr/lib', '/lib',
            '--symlink', 'usr/lib', '/lib64', '--dev', '/dev', '--proc', '/proc',
            '--tmpfs', '/tmp', '--tmpfs', '/run', '--tmpfs', '/var',
            '--ro-bind', '/etc/ld.so.cache', '/etc/ld.so.cache',
            # NGX validates the signed runtime even when entirely offline.
            '--ro-bind', '/etc/ssl/certs/ca-certificates.crt', '/etc/ssl/certs/ca-certificates.crt',
            '--ro-bind', '/sys/devices/system/cpu', '/sys/devices/system/cpu',
            '--perms', '0700', '--dir', '/private', '--perms', '0700', '--dir', '/private/runtime']
    if gpu:
        for path in ('/sys/module/nvidia', '/sys/bus/pci/drivers/nvidia', '/sys/module/nvidia_drm',
                     '/sys/module/nvidia_modeset', '/sys/module/nvidia_uvm'):
            spec += ['--ro-bind', path, path]
        for name in ('nvidia0', 'nvidiactl', 'nvidia-uvm'):
            spec += ['--dev-bind', '/dev/' + name, '/dev/' + name]
    return spec


def sandbox(args, nup, jobs):
    spec = namespace(args.mode != 'probe')
    spec += [
            '--size', str(512 << 20), '--tmpfs', '/game',
            '--bind', args.output / 'cache', '/game/cache',
            '--ro-bind', args.original / 'data', '/game/data',
            '--ro-bind', args.original / SDL, '/game/' + SDL,
            '--ro-bind', args.original / RUNTIME, '/game/' + RUNTIME,
            '--ro-bind', args.builder, '/builder/Longshot.x86_64',
            '--ro-bind', HERE / 'inside.py', '/inside.py', '--ro-bind', nup, nup]
    for name in DIAGNOSTIC:
        spec += ['--ro-bind', args.tools / name, '/game/' + name]
    if args.mode != 'probe':
        spec += ['--ro-bind', args.output / 'probe', '/probe']
    for name, val in inside_env(args, jobs).items():
        spec += ['--setenv', name, val]
    spec += ['--chdir', '/game']
    return list(map(str, spec))


def run(args):
    jobs = min(2, int(os.getenv('THOR_JOBS', '0')))
    require(jobs >= 1, 'run under host_slots.py')
    if args.warm_from:
        require(args.mode == 'take' and not args.output.resolve().is_relative_to(args.warm_from.resolve()),
                'keep the read-only pipeline source separate')
    for folder in (args.original, args.tools, args.builder.parent, HERE):
        require(not args.output.resolve().is_relative_to(folder.resolve()), 'choose separate scratch')
    require(args.output == args.output.resolve() and not args.output.exists() and
            args.output.parent.stat().st_uid == os.getuid() and
            (args.output.parent.stat().st_mode & 0o077) == 0, 'fresh private scratch required')
    require(not args.skip_story or args.new_game, 'story skip requires the disposable new game')
    require(not args.new_game or args.mode == 'take', 'only a take accepts new-game input')
    require(1 <= args.frames <= 32 and 0 <= args.skip <= 1000000 and 15 <= args.seconds <= 900,
            'invalid take bounds')
    local(args.output.parent)
    require(shutil.disk_usage(args.output.parent).free >= 6 << 30, 'insufficient free disk space')
    os.umask(0o077)
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    print('Checking original manifest and diagnostic build...', flush=True)
    nup, count = audit(args.original, args.tools, args.builder)
    stat = nup.stat()
    args.output.mkdir()
    cache = args.output / 'cache'
    cache.mkdir()
    (cache / 'capture').mkdir()
    if args.mode != 'probe':
        subprocess.run(['/usr/bin/g++', '-std=c++17', '-Wall', '-Wextra', '-Werror',
                        '-Wno-missing-field-initializers', HERE / 'gpu.cpp',
                        '-lvulkan', '-o', args.output / 'probe'], check=True,
                       env={'PATH': '/usr/bin', 'TMPDIR': str(args.output)})
    seeded = seed(args.warm_from, cache)
    spec = sandbox(args, nup, jobs)
    # Keep the owner's private content path out of the process command line.
    fd = os.memfd_create('isolated-arguments')
    try:
        with os.fdopen(fd, 'wb', closefd=False) as cfg:
            cfg.write(b'\0'.join(os.fsencode(x) for x in spec) + b'\0')
        os.lseek(fd, 0, 0)
        print(f'{count} build files verified. Entering isolated {args.mode}.', flush=True)
        with (args.output / 'private.log').open('xb') as log:
            cp = subprocess.run(['/usr/bin/bwrap', '--args', str(fd), '--', '/usr/bin/python3',
                                 '-IB', '/inside.py', args.mode, str(args.seconds), str(jobs)],
                                check=False, pass_fds=(fd,),
                                env={'PATH': '/usr/bin'}, stdin=subprocess.DEVNULL,
                                stdout=log, stderr=log, timeout=args.seconds + 60)
    finally:
        os.close(fd)
    require(all(digest(plain(args.warm_from / 'cache' / p)) == sha for p, sha in seeded.items()),
            'source pipeline cache changed')
    after = nup.stat()
    require((stat.st_ino, stat.st_size, stat.st_mtime_ns) ==
            (after.st_ino, after.st_size, after.st_mtime_ns), 'source metadata changed')
    result = {'mode': args.mode, 'verified_files': count, 'source_unchanged': True, 'jobs': jobs,
              'code': cp.returncode, 'pattern': args.pattern, 'frames': args.frames, 'skip': args.skip,
              'runtime': PIN[RUNTIME], 'builder': BUILDER, 'diagnostic': DIAGNOSTIC,
              'new_game': args.new_game, 'skip_story': args.skip_story, 'seeded': seeded,
              'net_namespace': os.readlink('/proc/self/ns/net')}
    with (args.output / 'outer.json').open('x') as f:
        json.dump(result, f, indent=2)
    require(cp.returncode == 0, 'sandbox failed, see private.log')
    meta = json.loads(plain(cache / 'isolated.json').read_text())
    require(meta['network'] != result['net_namespace'] and meta['mode'] == args.mode,
            'namespace check failed')
    print('PASS isolated', args.mode)


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    for field in ('original', 'tools', 'builder', 'output'):
        p.add_argument(field, type=Path)
    p.add_argument('--mode', choices=('probe', 'gpu', 'take'), default='probe')
    p.add_argument('--pattern', choices=('rgss', 'off', 'native'), default='rgss')
    p.add_argument('--frames', type=int, default=24)
    p.add_argument('--skip', type=int, default=64)
    p.add_argument('--warm-from', type=Path, help='seed with isolated play pipelines from a previous take')
    p.add_argument('--new-game', action='store_true', help='advance the disposable intro with A')
    p.add_argument('--skip-story', action='store_true', help='try Plus then A at the opening')
    p.add_argument('--seconds', type=int, default=150)
    run(p.parse_args())
