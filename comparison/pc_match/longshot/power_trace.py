"""Independent, read-only NVML power and cumulative-energy trace beside a resident pilot."""
from argparse import ArgumentParser
import ctypes as C
from datetime import datetime
import json
import os
from pathlib import Path
import time

from holdout import owner
from instrument import digest, require
from split import one_cpu


def trace(path, target, until):
    """Stop on a completed pilot or at the UTC deadline, whichever happens first."""
    owner(path.parent)
    require(path.parent == target.parent and not target.exists() and target != path,
            'use fresh sibling paths')
    remaining = until-time.time()
    require(1 < remaining <= 900, 'need a future deadline within 15 min')
    limit = time.monotonic()+remaining
    lib = C.CDLL('libnvidia-ml.so.1')

    def call(name, *args):
        code = getattr(lib, 'nvml'+name)(*args)
        require(code == 0, f'{name} failed {code}')

    def emit(item):
        handle.write(json.dumps(item, sort_keys=True, allow_nan=False)+'\n')
        handle.flush()

    with path.open('x') as handle:
        call('Init_v2')
        try:
            n = C.c_uint()
            call('DeviceGetCount_v2', C.byref(n))
            require(n.value == 1, 'need one device')
            device = C.c_void_p()
            call('DeviceGetHandleByIndex_v2', 0, C.byref(device))
            name = C.create_string_buffer(128)
            version = C.create_string_buffer(128)
            call('DeviceGetName', device, name, C.sizeof(name))
            call('SystemGetDriverVersion', version, C.sizeof(version))
            emit({'schema': 1, 'device': name.value.decode(), 'driver': version.value.decode(),
                  'deadline': until, 'sensor': 'nvmlDeviceGetPowerUsage', 'attributed': False})
            print('Power trace started', flush=True)
            while time.monotonic() < limit and time.time() < until:
                watts, energy = C.c_uint(), C.c_ulonglong()
                before = time.monotonic_ns()
                call('DeviceGetPowerUsage', device, C.byref(watts))
                call('DeviceGetTotalEnergyConsumption', device, C.byref(energy))
                after = time.monotonic_ns()
                emit({'time_ns': (before+after)//2, 'read_ns': after-before,
                      'gpu_mw': watts.value, 'gpu_mj': energy.value})
                if (target / 'index.json').is_file():
                    emit({'finished': True, 'index': digest(target / 'index.json')})
                    break
                time.sleep(.25)
            else:
                raise TimeoutError('meter window closed before the pilot finished')
        finally:
            call('Shutdown')
    print('Power trace complete', digest(path))


if __name__ == '__main__':
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('log', type=Path)
    parser.add_argument('target', type=Path)
    parser.add_argument('--until', type=datetime.fromisoformat, required=True)
    args = parser.parse_args()
    require(args.until.tzinfo, 'supply a timezone')
    one_cpu()
    os.umask(0o077)
    trace(args.log, args.target, args.until.timestamp())
