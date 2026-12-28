"""Bracket the resident pilot's busy and idle phases without polling its per-frame results."""
from contextlib import contextmanager
import ctypes as C
import math
import os
from pathlib import Path
import select
from statistics import median
import subprocess
import sys
import time

from instrument import HERE, require

sys.path.insert(0, str(HERE.parent))
from host_meter import counters, interval


def cpu_sample(core):
    """Record whole-host and the single submission thread's logical CPU separately."""
    want = {'cpu': 'cpu_ticks', f'cpu{core}': 'submit_ticks'}
    result = {'submit_cpu': core}
    with Path('/proc/stat').open() as stats:
        for row in stats:
            key, *rest = row.split()
            if key in want:
                ticks = [int(x) for x in rest[:8]]
                result[want.pop(key)] = [sum(ticks), ticks[3] + ticks[4]]
                if not want:
                    break
    require(not want, 'missing CPU counters')
    return result


@contextmanager
def monitor():
    """NVML and package counters. No PIDs, clock modifications or power-limit writes."""
    core, = os.sched_getaffinity(0)
    with counters(0) as sample:
        lib = C.CDLL('libnvidia-ml.so.1')
        dev = C.c_void_p()
        require(lib.nvmlDeviceGetHandleByIndex_v2(0, C.byref(dev)) == 0, 'missing meter')

        def clients(kind):
            n = C.c_uint()
            rc = getattr(lib, 'nvmlDeviceGet' + kind + 'RunningProcesses_v3')(dev, C.byref(n), None)
            require(rc in (0, 3, 7), 'client query failed')
            return None if rc == 3 else n.value

        def read():
            result = sample()
            require(result['nvml_devices'] == 1, 'expected one NVML device')
            temp = C.c_uint()
            code = lib.nvmlDeviceGetTemperature(dev, 0, C.byref(temp))
            result.update(temp_c=temp.value if not code else None, graphics_count=clients('Graphics'),
                          compute_count=clients('Compute'))
            result.update(cpu_sample(core))
            return result

        yield read


def idle(read, seconds):
    start = time.monotonic()
    samples = [read()]
    while (left := seconds - (time.monotonic()-start)) > 0:
        time.sleep(min(.25, left))
        samples.append(read())
    return samples


def quiet(samples):
    """Observe activity rather than assuming any registered graphics client is busy."""
    if len(samples) < 9:
        return False
    tail = samples[-9:]
    values = [x['gpu_utilization_pct'] for x in tail]
    return (tail[-1]['time_ns']-tail[0]['time_ns'] >= 1_900_000_000 and
            all(0 < b['time_ns']-a['time_ns'] <= 750_000_000 for a, b in zip(tail, tail[1:])) and
            0 <= min(values) and median(values) <= 5 and max(values) <= 15 and
            all(len({x[k] for x in tail}) == 1 for k in ('graphics_count', 'compute_count')))


def wait_quiet(read, seconds=25):
    deadline = time.monotonic()+seconds
    samples = [read()]
    while not quiet(samples):
        require(time.monotonic() < deadline, 'graphics device still active, defer measurement')
        time.sleep(.25)
        samples.append(read())
    return samples


def drive(command, path, settings, *, read=None, idle_seconds=0):
    """Let the worker own its device while waiting for host-controlled energy brackets."""
    warm, cycles, shadow = settings
    data = bytearray()
    observations = {}
    with (path / 'stderr.txt').open('xb') as stderr, (path / 'stdout.txt').open('xb') as stdout:
        with subprocess.Popen(command, cwd=path, env={'PATH': '/usr/bin'}, stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE, stderr=stderr, bufsize=0) as proc:
            def send(message):
                require(proc.stdin.write(message) == len(message), 'worker pipe closed')

            def receive(label, samples=None):
                token = ('RESIDENT ' + label + '\n').encode()
                deadline = time.monotonic() + 180.
                while not data.endswith(token):
                    ready = select.select([proc.stdout], [], [], .25)[0]
                    if ready:
                        block = os.read(proc.stdout.fileno(), 65536)
                        require(block and len(data) < 1 << 20, 'worker stopped before ' + label)
                        data.extend(block)
                    if samples is not None:
                        samples.append(read())
                    require(time.monotonic() < deadline, 'worker timeout during ' + label)

            try:
                send(f'RZ1 {warm} {cycles} {shadow}\n'.encode())
                receive('READY')
                if read:
                    observations['before'] = idle(read, idle_seconds)
                    observations['warm'] = [read()]
                send(b'go\n')
                receive('BUSY', observations.get('warm'))
                if read:
                    observations['busy'] = [read()]
                send(b'go\n')
                receive('DONE', observations.get('busy'))
                if read:
                    observations['after'] = idle(read, idle_seconds)
                send(b'go\n')
                tail, _ = proc.communicate(timeout=180)
                data.extend(tail)
                require(proc.returncode == 0, 'resident worker failed after measurement')
            finally:
                if proc.poll() is None:
                    proc.kill()
                    proc.wait()
                stdout.write(data)
    return observations


def parse(lines, warm, cycles, shadow):
    require([s.split()[1] for s in lines if s.startswith('RESIDENT ')] == ['READY', 'BUSY', 'DONE']
            and lines.count('RZ_SNAPSHOTS 3') == 1, 'missing phase or snapshot')
    args, = [s.split()[1:] for s in lines if s.startswith('RZ1 ')]
    require(tuple(map(int, args[:3])) == (warm, cycles, shadow) and len(args) == 7, 'wrong launch')
    mask, period = int(args[3]), float(args[4])
    start, end = map(int, args[5:])
    require(0 < mask < 2**64 and not mask & (mask+1) and math.isfinite(period) and
            0 < period <= 1e6 and 0 < start < end, 'bad clock format')
    entries = [list(map(int, s.split()[1:])) for s in lines if s.startswith('RZ_T ')]
    require([r[0] for r in entries] == list(range((cycles+warm+2)*24)), 'incomplete timestamps')
    durations = [((b-a) & mask) * period / 1000 for _, a, b in entries]
    require(all(math.isfinite(t) and t > 0 for t in durations), 'invalid GPU ticks')
    busy = durations[(warm+1)*24:-24]
    require(len(busy) == cycles*24 and sum(busy)*1000 <= 1.01*(end-start), 'impossible dispatch duration')

    def window(first, limit, start_cycle=0, stop_cycle=None):
        samples = sorted(t for i, t in enumerate(busy) if first <= i % 24 < limit and
                         start_cycle <= i//24 < (stop_cycle or cycles))
        require(samples, 'empty timing window')
        return {'n': len(samples), 'median_us': median(samples), 'max_us': samples[-1],
                'p95_us': samples[math.ceil(.95*len(samples))-1]}

    return {'start_ns': start, 'end_ns': end, 'worker_seconds': (end-start)/1e9,
            'dispatch_seconds': sum(busy)/1e6, 'frames': len(busy),
            'all': window(0, 24), 'probe': window(0, 7), 'settled': window(12, 24),
            'settled_first_quarter': window(12, 24, 0, max(1, cycles//4)),
            'settled_last_quarter': window(12, 24, cycles-max(1, cycles//4))}


def energy(observations, clocks, gpu):
    """Shared-domain sensitivity only. Before and after idle power can differ."""
    result = {}
    previous = None
    for label in ('before', 'warm', 'busy', 'after'):
        samples = observations[label]
        require(len(samples) >= 2, 'insufficient samples')
        for row in samples:
            require(row['gpu_name'] == gpu and row['nvml_devices'] == 1 and row['gpu_index'] == 0,
                    'meter is on a different GPU')
            if previous:
                require(row['driver'] == previous['driver'], 'changed driver')
                interval(previous, row)
            previous = row
        span = interval(samples[0], samples[-1])
        if label == 'busy':
            require(samples[0]['time_ns'] <= clocks['start_ns'] < clocks['end_ns'] <= samples[-1]['time_ns'],
                    'busy endpoints omit part of the worker')
        result[label] = {k: span[k] for k in ('seconds', 'gpu_joules', 'gpu_watts',
                                               'cpu_package_joules', 'cpu_package_watts')}
        for field in ('graphics_mhz', 'gpu_utilization_pct', 'temp_c', 'graphics_count', 'compute_count'):
            values = [s[field] for s in samples if s[field] is not None]
            result[label][field] = [min(values), max(values)] if values else None
        result[label]['samples'] = len(samples)
        core = samples[0]['submit_cpu']
        require(all(s['submit_cpu'] == core for s in samples), 'different CPU affinity')
        result[label]['submit_cpu'] = core
        for domain in ('cpu', 'submit'):
            field = domain + '_ticks'
            ticks, available = [b-a for a, b in zip(samples[0][field], samples[-1][field], strict=True)]
            result[label][domain + '_busy_pct'] = (100*(ticks-available)/ticks
                                                    if 0 <= available <= ticks and ticks else None)
    active = result['busy']
    result['dispatch_fraction'] = clocks['dispatch_seconds']/active['seconds']
    result['worker_fraction'] = clocks['worker_seconds']/active['seconds']
    result['shared_gpu_mj_per_input'] = 1000*active['gpu_joules']/clocks['frames']
    result['shared_gpu_above_idle_mj_per_input'] = [
        1000*(active['gpu_joules'] - result[label]['gpu_watts']*active['seconds'])/clocks['frames']
        for label in ('before', 'after')]
    result['attributed'] = False
    return result
