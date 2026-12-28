"""Control for NVML energy and power at sustained low GPU utilization."""
from argparse import ArgumentParser
import ctypes as C
import json
import os
from pathlib import Path
import time

from resident import digest, monitor, one_cpu, owner, plain, quiet, read, require, save, wait_quiet
from host_meter import interval


def collect():
    with monitor() as sample:
        before = wait_quiet(sample, seconds=5)
        lib = C.CDLL('libnvidia-ml.so.1')
        device = C.c_void_p()
        require(lib.nvmlDeviceGetHandleByIndex_v2(0, C.byref(device)) == 0, 'missing meter')
        records = []
        for _ in range(49):
            time.sleep(.25)
            item = sample()
            mw = C.c_uint()
            require(lib.nvmlDeviceGetPowerUsage(device, C.byref(mw)) == 0, 'missing power reading')
            item.update(gpu_mw=mw.value, sensor_delay_ns=time.monotonic_ns()-item['time_ns'])
            records.append(item)
        return {'before': before, 'readings': records}


def calculate(record):
    data = record['readings']
    samples = record['before'][-9:] + data
    require(len(data) == 49 and all(quiet(samples[i:i+9]) for i in range(len(data)+1)),
            'insufficient low-utilization interval')
    require(all(s['gpu_mw'] >= 0 and 0 <= s['sensor_delay_ns'] < 100_000_000 for s in data),
            'poorly aligned power readings')

    def summarize(rows):
        span = interval(rows[0], rows[-1])
        energies = []
        for a, b in zip(rows, rows[1:]):
            dt = interval(a, b)['seconds']
            energies.append((a['gpu_mw']+b['gpu_mw'])*dt/2000)
        return {'seconds': span['seconds'], 'reported_watts': sum(energies)/span['seconds'],
                'counter_watts': span['gpu_watts'], 'cpu_package_watts': span['cpu_package_watts'],
                'peak_gpu_pct': max(r['gpu_utilization_pct'] for r in rows),
                'graphics_mhz': [min(r['graphics_mhz'] for r in rows), max(r['graphics_mhz'] for r in rows)]}

    return {'observed': summarize(data), 'quarters': [summarize(data[i:i+13]) for i in range(0, 48, 12)],
            'driver': data[0]['driver'], 'gpu': data[0]['gpu_name'], 'attributed': False}


if __name__ == '__main__':
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('record', type=Path)
    parser.add_argument('--verify')
    args = parser.parse_args()
    os.umask(0o077)
    one_cpu()
    owner(args.record.parent)
    if args.verify:
        require(digest(plain(args.record)) == args.verify, 'different idle trace')
    else:
        require(not args.record.exists() and args.record.suffix == '.json', 'use a fresh JSON file')
        save(args.record, collect())
    report = calculate(read(args.record))
    report['record'] = digest(plain(args.record))
    print(json.dumps(report, allow_nan=False, sort_keys=True))
