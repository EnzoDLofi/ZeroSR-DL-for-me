"""Internal bubblewrap entrypoint. No direct use on the host."""
import json
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path('/game')
CACHE = ROOT / 'cache'
RUNTIME = ROOT / 'ngx/libnvidia-ngx-dlss.so.310.9.16'
CONTROL = Path('/private/runtime/control.sock')
BUILDER = Path('/builder/Longshot.x86_64')
PROGRAM = ROOT / 'longshot-game'
OUTPUT = CACHE / 'capture'


def ensure(ok, reason):
    if not ok:
        raise RuntimeError(reason)


def preflight(mode, jobs):
    ensure(os.getcwd() == str(ROOT) and os.getpid() < 16 and Path(__file__) == Path('/inside.py'),
           'only run inside the dedicated namespace')
    ensure(not any(os.getenv(key) for key in ('DISPLAY', 'WAYLAND_DISPLAY', 'PULSE_SERVER',
           'DBUS_SESSION_BUS_ADDRESS', 'SSH_AUTH_SOCK', 'HOS_CONTROL_MEM')), 'ambient services')
    ensure(not Path('/dev/input').exists() and not Path('/dev/snd').exists(), 'host input or audio')
    ensure(not list(Path('/run').iterdir()) and not list(Path('/tmp').iterdir()), 'shared services')
    ensure(os.getenv('HOS_SANDBOX') == 'strict' and os.getenv('HOS_HEADLESS') == '1' and
           os.getenv('HOS_AUDIO') == '0' and os.getenv('HOME') == '/private', 'unsafe environment')
    ensure(os.getenv('ZERO_LS_CAPTURE') == str(OUTPUT) and not list(OUTPUT.iterdir()), 'stale capture')
    ensure(socket.if_nameindex() == [(1, 'lo')], 'network interfaces')
    ensure(len(Path('/proc/net/route').read_text().splitlines()) == 1, 'network route')
    ensure('CapEff:\t0000000000000000' in Path('/proc/self/status').read_text(), 'capabilities')
    ensure(not any((ROOT / field).exists() for field in ('user', 'config', 'settings', 'saves')),
           'existing settings or saves')
    home = [p for p in Path('/home').rglob('*') if not p.is_dir()]
    ensure(len(home) == 1 and home[0].suffix.lower() == '.nup', 'unexpected home files')
    for path in (Path('/etc/ssl/certs/ca-certificates.crt'), PROGRAM, ROOT / 'longshot_vk.so', ROOT / 'libSDL2-2.0.so.0', ROOT / 'data',
                 ROOT / 'data/image.bin', ROOT / 'data/longshot_romfs.idx', home[0], RUNTIME, BUILDER):
        ensure(os.statvfs(path).f_flag & os.ST_RDONLY, 'writable original mount')
    permitted = sorted(os.sched_getaffinity(0))[-jobs:]
    os.sched_setaffinity(0, permitted)
    ensure(1 <= len(os.sched_getaffinity(0)) <= jobs <= 2, 'CPU share')
    ensure((mode == 'probe') == (not list(Path('/dev').glob('nvidia*'))), 'GPU access')
    profile = Path('/private/profile')
    ensure(not profile.exists() and str(profile) == os.getenv('LONGSHOT_PROFILE'), 'existing profile')
    profile.mkdir(mode=0o700)
    with (profile / 'profile.json').open('x') as f:
        json.dump({'v': 1, 'name': 'Offline diagnostics', 'game': str(home[0])}, f)
    return {'network': os.readlink('/proc/self/ns/net'), 'loopback_only': True,
            'content_read_only': True, 'no_sessions': True, 'mode': mode, 'jobs': len(permitted)}


def quit_local():
    # This socket exists only inside the mount namespace. The only request
    # sent is the documented, graceful close command to this test builder.
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as control:
        control.settimeout(2)
        control.connect(str(CONTROL))
        control.sendall(b'{"id":1,"cmd":"quit"}\n')
        data = control.makefile('rb').readline(4096)
        return json.loads(data).get('quitting') is True


def status():
    peak = resident = 0
    loaded = False
    for file in Path('/proc').glob('[0-9]*/status'):
        try:
            for line in file.read_text().splitlines():
                if line.startswith('VmRSS:'):
                    resident += int(line.split()[1]) * 1024
                if line.startswith(('RssAnon:', 'RssShmem:')):
                    peak += int(line.split()[1]) * 1024
            if (file.parent / 'exe').resolve() == PROGRAM:
                with (file.parent / 'maps').open() as maps:
                    for line in maps:
                        fields = line.rstrip().split(maxsplit=5)
                        if len(fields) == 6 and 'x' in fields[1]:
                            file_path = fields[5]
                            if file_path == str(RUNTIME) or file_path == f'/memfd:{RUNTIME} (deleted)':
                                loaded = True
        except (OSError, ValueError):
            continue
    return peak, resident, loaded


def cache_bytes():
    total = 0
    for p in CACHE.rglob('*'):
        if p.is_file() and not p.is_symlink():
            try:
                total += p.stat().st_blocks * 512
            except FileNotFoundError:
                pass  # temporary files can be renamed between the scan and stat
    return total


def rejected():
    with (CACHE / 'provider.log').open('rb') as f:
        text = f.read(512 * 1024)
        if len(text) == 512 * 1024:
            f.seek(-64 * 1024, os.SEEK_END)
            text += f.read(64 * 1024)
    return any(message in text for message in (b'vk: create_device failed', b'nothing is drawn',
                                              b'ZERO_LS incomplete', b'NGX did not start',
                                              b'NGX did not load', b'vk: NVIDIA DLSS: not available'))


def take(state, seconds):
    started = time.monotonic()
    reason = 'deadline'
    state.update(max_private_bytes=0, max_resident_bytes=0, active_runtime=False, graceful=False)
    with ((CACHE / 'provider.log').open('xb') as log,
          subprocess.Popen([BUILDER, 'game', PROGRAM, '--user', '/game/user'],
                           stdin=subprocess.DEVNULL, stdout=log, stderr=log) as app):
        while app.poll() is None and time.monotonic() - started < seconds:
            mem, resident, loaded = status()
            state['max_resident_bytes'] = max(resident, state['max_resident_bytes'])
            state['max_private_bytes'] = max(mem, state['max_private_bytes'])
            state['active_runtime'] |= loaded
            if resident > 6912 << 20:
                reason = 'memory'
                break
            if rejected():
                reason = 'provider-failed'
                break
            if cache_bytes() > 2304 << 20:
                reason = 'disk'
                break
            if (OUTPUT / 'capture.done').is_file() and (OUTPUT / 'capture.done').stat().st_size:
                reason = 'captured'
                break
            time.sleep(.35)
        if app.poll() is None:
            try:
                state['graceful'] = quit_local()
            except (OSError, ValueError):
                pass
            try:
                app.wait(timeout=20 if state['graceful'] else 2)
            except subprocess.TimeoutExpired:
                app.terminate()
                try:
                    app.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    app.kill()
                    app.wait()
        else:
            reason = 'exited'
        state.update(reason=reason, code=app.returncode)
    # Keep the private diagnostics, discard the disposable profile with the namespace.
    logs = ROOT / 'diagnostics/logs/longshot_log.txt'
    if logs.is_file() and not logs.is_symlink() and logs.stat().st_size < 64 << 20:
        with (CACHE / 'game.log').open('xb') as out:
            out.write(logs.read_bytes())


def main():
    mode, seconds, jobs = sys.argv[1:]
    state = preflight(mode, int(jobs))
    if mode in ('gpu', 'take'):
        text = subprocess.check_output(['/probe'], text=True, timeout=25)
        ensure('NVIDIA' in text, 'unexpected GPU')
        state['gpu'] = text.strip()
    if mode == 'take':
        take(state, int(seconds))
    with (CACHE / 'isolated.json').open('x') as f:
        json.dump(state, f, indent=2)
    if mode == 'take':
        ensure(state['reason'] == 'captured' and state['code'] == 0 and state['graceful'] and
               state['active_runtime'], 'incomplete or unverified take')


if __name__ == '__main__':
    main()
