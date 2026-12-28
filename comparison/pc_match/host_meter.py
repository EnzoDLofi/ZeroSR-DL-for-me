"""Read-only shared-domain counters. These measurements cannot isolate a process."""
from contextlib import contextmanager
import ctypes as C
from pathlib import Path
import time


class Utilization(C.Structure):
    _fields_ = [('gpu', C.c_uint), ('memory', C.c_uint)]


def interval(before, after):
    seconds = (after['time_ns'] - before['time_ns']) / 1e9
    if seconds <= 0:
        raise ValueError('empty meter interval')
    if before['gpu_name'] != after['gpu_name'] or before['gpu_index'] != after['gpu_index']:
        raise ValueError('changed energy device')
    delta = after['gpu_mj'] - before['gpu_mj']
    if delta < 0:
        raise ValueError('GPU energy counter reset')
    package_joules = None
    if before['packages'] and before['packages'].keys() == after['packages'].keys():
        total = 0
        for key, (a, limit) in before['packages'].items():
            b, end_limit = after['packages'][key]
            # Refuse ambiguous drops. Intervals here are seconds, not hours.
            if (limit != end_limit or not 0 <= min(a, b) <= max(a, b) <= limit or
                    (b < a and not (a > .9 * limit and b < .1 * limit))):
                raise ValueError('CPU package counter reset')
            total += b - a if b >= a else limit + b - a
        package_joules = total / 1e6
    return dict(seconds=seconds, gpu_joules=delta / 1000, gpu_watts=delta / (1000 * seconds),
                cpu_package_joules=package_joules,
                cpu_package_watts=None if package_joules is None else package_joules / seconds,
                before=before, after=after, scope='whole-device counters during replay and validation')


@contextmanager
def counters(index=0):
    """Use millijoules from NVML, microjoules from readable Linux CPU packages."""
    if not 0 <= index < 2**31:
        raise ValueError('invalid NVML index')
    lib = C.CDLL('libnvidia-ml.so.1')

    def call(name, *args, accept=(0,)):
        rc = getattr(lib, name)(*args)
        if rc not in accept:
            raise RuntimeError(f'{name} failed with NVML result {rc}')
        return rc

    call('nvmlInit_v2')
    try:
        device = C.c_void_p()
        call('nvmlDeviceGetHandleByIndex_v2', index, C.byref(device))
        name = C.create_string_buffer(128)
        call('nvmlDeviceGetName', device, name, C.sizeof(name))
        driver = C.create_string_buffer(128)
        call('nvmlSystemGetDriverVersion', driver, C.sizeof(driver))
        devices = C.c_uint()
        call('nvmlDeviceGetCount_v2', C.byref(devices))
        packages = {}
        for domain in Path('/sys/class/powercap').glob('intel-rapl:[0-9]*'):
            try:
                key = (domain / 'name').read_text().strip()
                if not key.startswith('package-'):
                    continue
                sensor = domain / 'energy_uj'
                int(sensor.read_text())
                packages[key] = sensor, int((domain / 'max_energy_range_uj').read_text())
            except (OSError, ValueError):
                continue

        def in_use(kind):
            n = C.c_uint()
            code = call('nvmlDeviceGet' + kind + 'RunningProcesses_v3', device, C.byref(n), None,
                        accept=(0, 3, 7))
            return None if code == 3 else bool(n.value)

        def read():
            util, mhz = Utilization(), C.c_uint()
            call('nvmlDeviceGetUtilizationRates', device, C.byref(util))
            call('nvmlDeviceGetClockInfo', device, 0, C.byref(mhz))
            graphics, compute = in_use('Graphics'), in_use('Compute')
            start = time.monotonic_ns()
            gpu = C.c_ulonglong()
            call('nvmlDeviceGetTotalEnergyConsumption', device, C.byref(gpu))
            values = {key: [int(path.read_text()), limit] for key, (path, limit) in packages.items()}
            end = time.monotonic_ns()
            return dict(time_ns=(start + end) // 2, sample_ns=end - start, packages=values,
                        gpu_index=index, gpu_name=name.value.decode(), nvml_devices=devices.value,
                        driver=driver.value.decode(),
                        gpu_mj=gpu.value, gpu_utilization_pct=util.gpu, graphics_mhz=mhz.value,
                        graphics_clients=graphics, compute_clients=compute)

        yield read
    finally:
        call('nvmlShutdown')
