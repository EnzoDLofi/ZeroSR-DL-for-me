"""No GPU, runtime, private archive, or live driver is required by these tests."""
from contextlib import nullcontext, redirect_stdout
from hashlib import sha256
from io import StringIO
import json
from pathlib import Path
from statistics import median
import sys
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent / 'longshot'))
import resident
import resident_meter as meter
import resident_report as report
import power_trace as trace
import power_report
import power_idle


def sample(i, load=2, clients=6):
    return dict(time_ns=i*250_000_000, gpu_utilization_pct=load, graphics_count=clients,
                compute_count=1, gpu_name='mock', driver='fake', nvml_devices=1, gpu_index=0,
                gpu_mj=i*500, cpu_ticks=[100*i, 10*i], submit_ticks=[16*i, 8*i], submit_cpu=2,
                graphics_mhz=200, temp_c=61, packages={'package-0': [2_000_000*i, 10**10]})


def clocks(warm=1, cycles=2, shadow=0, units=50):
    # The first timestamp in every pair is close to a synthetic 16-bit wrap.
    return ['RESIDENT READY', 'RESIDENT BUSY', 'RESIDENT DONE', 'RZ_SNAPSHOTS 3',
            f'RZ1 {warm} {cycles} {shadow} 65535 1000 1100000000 1400000000',
            *[f'RZ_T {i} 65516 {units-20}' for i in range((warm+cycles+2)*24)]]


def readings():
    return {key: [sample(i), sample(i+1 if i != 4 else 6)]
            for key, i in zip(('before', 'warm', 'busy', 'after'), (0, 2, 4, 7))}


class MeterTest(unittest.TestCase):
    def test_idle_is_gpu_activity_with_stable_clients(self):
        data = [sample(i) for i in range(9)]
        self.assertTrue(meter.quiet(data))  # six clients and 90 percent whole-host CPU load
        self.assertTrue(meter.quiet([sample(0, 97)] + data))
        self.assertFalse(meter.quiet(data[:-1]))
        self.assertFalse(meter.quiet(data[:-1] + [sample(8, clients=5)]))
        self.assertFalse(meter.quiet(data[:-1] + [sample(8, 16)]))
        self.assertFalse(meter.quiet(data[:-1] + [sample(12)]))
        self.assertFalse(meter.quiet([sample(i, 6) for i in range(10)]))
        self.assertFalse(meter.quiet([sample(i//2) for i in range(9)]))

    def test_idle_can_recover_or_defer(self):
        with patch.object(meter.time, 'sleep') as sleeper:
            getter = iter([sample(0, 98)] + [sample(i) for i in range(1, 10)])
            self.assertEqual(meter.wait_quiet(getter.__next__)[-1], sample(9))
            self.assertEqual(sleeper.call_count, 9)
            with self.assertRaisesRegex(ValueError, 'defer'):
                meter.wait_quiet(lambda: sample(1, 100), 0)

    def test_wrap_and_incomplete_windows(self):
        data = clocks()
        parsed = meter.parse(data, 1, 2, 0)
        self.assertEqual(parsed['all']['median_us'], 50.)
        self.assertEqual(parsed['probe']['n'], 14)
        self.assertEqual(parsed['settled']['n'], 24)
        self.assertEqual(parsed['frames'], 48)
        with self.assertRaisesRegex(ValueError, 'launch'):
            meter.parse(data, 1, 2, 1)
        with self.assertRaisesRegex(ValueError, 'incomplete'):
            meter.parse(data[:-1], 1, 2, 0)
        with self.assertRaisesRegex(ValueError, 'ticks'):
            meter.parse(clocks(units=65536), 1, 2, 0)
        with self.assertRaisesRegex(ValueError, 'impossible'):
            meter.parse(clocks(units=65000), 1, 2, 0)

    def test_real_pipe_brackets_worker_without_gpu(self):
        worker = r"""
import time
assert input() == "RZ1 1 2 1"
for key in ("READY", "BUSY", "DONE"):
    print("RESIDENT", key, flush=True)
    assert input() == "go"
    if key == "BUSY":
        start = time.monotonic_ns()
        end = time.monotonic_ns()
print(start, end)
"""
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            observations = meter.drive([sys.executable, '-B', '-c', worker], path, (1, 2, 1),
                                       read=time.monotonic_ns, idle_seconds=.002)
            begin, end = map(int, (path / 'stdout.txt').read_text().splitlines()[-1].split())
        self.assertLess(observations['warm'][-1], observations['busy'][0])
        self.assertLess(observations['busy'][0], begin)
        self.assertGreater(observations['busy'][-1], end)
        self.assertGreater(observations['after'][0], observations['busy'][-1])

    def test_aggregate_no_attribution(self):
        parsed = meter.parse(clocks(), 1, 2, 0)
        power = meter.energy(readings(), parsed, 'mock')
        self.assertEqual(power['busy']['cpu_busy_pct'], 90.)
        self.assertEqual(power['busy']['submit_busy_pct'], 50.)
        self.assertEqual(power['busy']['cpu_package_watts'], 8.)
        self.assertEqual(power['busy']['gpu_watts'], 2.)
        self.assertEqual(power['shared_gpu_above_idle_mj_per_input'], [0., 0.])
        self.assertFalse(power['attributed'])
        drift = readings()
        drift['busy'][-1]['gpu_mj'] = 0
        with self.assertRaisesRegex(ValueError, 'reset'):
            meter.energy(drift, parsed, 'mock')
        with self.assertRaisesRegex(ValueError, 'omit'):
            meter.energy(readings(), {**parsed, 'end_ns': 2_000_000_000}, 'mock')

    def test_trimmed_power_requires_internal_samples(self):
        data = [sample(i) for i in range(9)]
        data[-1]['gpu_mj'] += 9000
        self.assertEqual(report.interior(data), {'seconds': 1., 'gpu_watts': 2.})
        self.assertIsNone(report.interior(data[:6]))

    def test_power_trace_stops_when_receipt_arrives(self):
        class Fake:
            stopped = False

            def __getattr__(self, key):
                def invoke(*params):
                    if key == 'nvmlDeviceGetCount_v2':
                        params[0]._obj.value = 1
                    elif key == 'nvmlDeviceGetName':
                        params[1].value = b'mock'
                    elif key == 'nvmlSystemGetDriverVersion':
                        params[0].value = b'driver'
                    elif key == 'nvmlDeviceGetPowerUsage':
                        params[1]._obj.value = 15000
                    elif key == 'nvmlDeviceGetTotalEnergyConsumption':
                        params[1]._obj.value = 90000
                    elif key == 'nvmlShutdown':
                        self.stopped = True
                    return 0
                return invoke

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp).resolve()
            out = path / 'meter.jsonl'
            experiment = path / 'probe'
            driver = Fake()

            def complete(_):
                experiment.mkdir()
                (experiment / 'index.json').write_bytes(b'proof')

            with patch.object(trace, 'owner'), patch.object(trace.C, 'CDLL', return_value=driver), \
                 patch.object(trace.time, 'sleep', complete), redirect_stdout(StringIO()):
                trace.trace(out, experiment, time.time()+5)
            rows = [json.loads(s) for s in out.read_text().splitlines()]
            self.assertTrue(driver.stopped)
            self.assertEqual(rows[0]['device'], 'mock')
            self.assertEqual(rows[1]['gpu_mw'], 15000)
            self.assertEqual(rows[2]['gpu_mj'], 90000)
            self.assertEqual(rows[3]['index'], sha256(b'proof').hexdigest())

    def test_independent_sensor_interpolation(self):
        data = [dict(time_ns=i*250_000_000, gpu_mw=15_000+i*1000, gpu_mj=i*5000) for i in range(10)]
        result = power_report.compare(data, 125_000_000, 1_875_000_000)
        self.assertAlmostEqual(result['sensor_watts'], 19.)
        self.assertAlmostEqual(result['counter_watts'], 20.)
        self.assertEqual(result['samples'], 7)
        with self.assertRaisesRegex(ValueError, 'coverage'):
            power_report.compare(data, -1, 500_000_000)
        with self.assertRaisesRegex(ValueError, 'gapped'):
            power_report.compare(data[:1] + data[4:], 1, 1_500_000_000)
        data[4]['gpu_mj'] = 1
        with self.assertRaisesRegex(ValueError, 'reset'):
            power_report.compare(data, 1, 1_500_000_000)

    def test_idle_requires_continuous_low_activity(self):
        data = [dict(sample(i), gpu_mw=3000, sensor_delay_ns=100) for i in range(58)]
        bundle = {'before': data[:9], 'readings': data[9:]}
        result = power_idle.calculate(bundle)
        self.assertAlmostEqual(result['observed']['reported_watts'], 3.)
        self.assertAlmostEqual(result['observed']['counter_watts'], 2.)
        self.assertEqual(len(result['quarters']), 4)
        data[30]['gpu_utilization_pct'] = 80
        with self.assertRaisesRegex(ValueError, 'interval'):
            power_idle.calculate(bundle)

    def test_complete_receipt_and_tamper(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name).resolve()
        args = SimpleNamespace(**{k: root / k for k in ('output', 'public', 'archive', 'probe', 'validator',
                               'bin', 'trial', 'baseline', 'dlss', 'fsr4')}, mode='validate')
        (args.validator / 'lib').mkdir(parents=True)
        (args.validator / 'lib/libVkLayer_khronos_validation.so').touch()
        gpu = '1 2 3 mock'
        refs = {}
        for arm in resident.ARMS:
            refs[arm] = {'rgba': sha256(arm.encode()).hexdigest()}
            if arm in resident.ARMS[:2]:
                refs[arm].update(trace=[[0, max(0, f-6), int(f >= 7), 0 if f >= 7 else -1]
                                        for f in range(24)], enhanced=14 if arm == 'trial' else None)
            else:
                refs[arm].update(gpu=gpu, signals='all', provider=arm, camera='rt', settings=[])

        def worker(command, folder, settings, *, read, idle_seconds):
            arm = command[0].name
            ref = refs[arm]
            text = [f'gpu {gpu}', *clocks(*settings, units=100 if arm == 'trial' else 50)]
            if arm in resident.ARMS[:2]:
                text.append(f'RZ_PROBE {int(arm == "trial")} 42')
                for f, row in enumerate(ref['trace']):
                    n = max(0, f-9) if arm == 'trial' else 0
                    text.append('RZ_Z ' + ' '.join(map(str, [f, *row, n])))
            else:
                text.extend(f'{key} {ref[key]}' for key in ('provider', 'camera', 'signals'))
                if arm == 'fsr4':
                    (folder / 'fsr4.log').write_text("selected_id=0xf5a5ca1f01001001 selected='4.1.1 Vulkan INT8'"
                                                     " [shader-source] source=original version=4.1.1 model=int8"
                                                     " [int8] shader patches=exact"
                                                     " detailed_logging=disabled")
            (folder / 'stdout.txt').write_text('\n'.join(text))
            validation = 'vkCreateDevice layer callstack VK_LAYER_KHRONOS_validation libVkLayer_khronos_validation.so'
            (folder / 'stderr.txt').write_text(validation if read is None else '')
            (folder / 'out.rgba').write_bytes(arm.encode())
            return readings() if read else {}

        identity = {'build': 'test', 'gpu': 'mock', 'pilot': 'pilot', 'candidate': {'public': 'mock'},
                    'workers': {}, 'runtime': {}, 'probe': {}}
        with patch.object(resident, 'preflight', return_value=(None, None, identity)), \
             patch.object(resident, 'reference', return_value=refs), patch.object(resident, 'owner'), \
             patch.object(resident, 'local'), patch.object(resident, 'sync_options', return_value=[]), \
             patch.object(resident, 'monitor', lambda: nullcontext(sample)), \
             patch.object(resident, 'wait_quiet', return_value=[sample(i) for i in range(9)]), \
             patch.object(resident, 'command', lambda _, args: [args[0], '--']), \
             patch.object(resident, 'drive', worker), redirect_stdout(StringIO()):
            resident.experiment(args)
            args.mode, args.validation = 'run', args.output
            args.validated = resident.digest(args.validation / 'index.json')
            args.output = root / 'timed'
            args.warm, args.cycles, args.idle, args.shadow = 1, 4, 2., True
            resident.experiment(args)
        manifest = args.output / 'index.json'
        index = resident.read(manifest)
        self.assertEqual(len(index['runs']), 16)
        self.assertEqual(index['paired']['baseline']['dispatch']['median'], 2.)
        view = report.summary(args.output, resident.digest(manifest))
        self.assertEqual(view['arms']['trial']['enhanced'], 14)
        self.assertEqual(view['arms']['baseline']['enhanced'], 0)
        self.assertEqual(view['arms']['dlss']['changed_clients'], [])
        self.assertEqual(view['arms']['trial']['settled_p95_us']['rounds'], [100.]*4)
        self.assertFalse(view['attributed'])
        self.assertFalse(view['energy_validated'])
        self.assertEqual(set(view['paired']['baseline']), {'dispatch', 'elapsed'})
        with self.assertRaisesRegex(ValueError, 'timing'):
            report.summary(args.validation, args.validated)
        self.assertFalse(list(root.rglob('out.rgba')))
        changed = args.output / '0-trial/stdout.txt'
        changed.write_text(changed.read_text().replace('RZ_PROBE 1', 'RZ_PROBE 0'))
        with self.assertRaisesRegex(ValueError, 'records'):
            resident.audit(args.output, resident.digest(manifest))
        with self.assertRaisesRegex(ValueError, 'controller'):
            resident.inspect(changed.parent, 'trial', refs, (1, 4, 1), False, refs['trial']['rgba'])

    def test_archived_profile_and_failed_energy_control(self):
        folder = Path(__file__).resolve().parent / 'evidence/resident'

        def load(name):
            return json.loads((folder / (name + '.json')).read_text())

        regular, shadow = load('production'), load('shadow')
        for key in ('pilot', 'public', 'validation', 'gpu', 'runtime', 'build', 'workers', 'probes', 'streams'):
            self.assertEqual(regular[key], shadow[key])
        self.assertEqual(regular['public'], '1a77698337398247f559e03b2c88eb732bc6ca864682db16ae5967aca3eef536')
        self.assertEqual(len(set(regular['streams'].values())), 4)
        self.assertEqual(regular['workers']['trial'], 'bd1f55dcad91c1119a1ba51107183c5f7a469c97fa156b04d07ff89fc997eeb6')
        for record, expected, cycles, medians in ((regular, False, 256, [681, 838, 656, 1186]),
                                                   (shadow, True, 64, [667, 824, 661, 1192])):
            self.assertIs(record['shadow'], expected)
            self.assertEqual(record['cycles'], cycles)
            self.assertEqual(record['order'], resident.ORDER)
            self.assertFalse(record['attributed'] or record['energy_validated'])
            self.assertEqual(record['arms']['trial']['enhanced'], 14)
            self.assertEqual(record['arms']['baseline']['enhanced'], 0)
            for arm, published in zip(resident.ARMS, medians, strict=True):
                part = record['arms'][arm]
                if arm in resident.ARMS[:2]:
                    self.assertEqual((part['crops'], part['locked']), (16, 17))
                self.assertEqual(part['changed_clients'] + part['unknown_clients'], [])
                self.assertEqual(round(median(part['settled_median_us']['rounds'])), published)
                if arm != 'trial':
                    self.assertEqual(set(record['paired'][arm]), {'dispatch', 'elapsed'})
                    ratios = resident.paired(part['settled_median_us']['rounds'],
                                             record['arms']['trial']['settled_median_us']['rounds'])
                    self.assertEqual(record['paired'][arm]['dispatch'], ratios)
        self.assertEqual(load('sensors')['index'], shadow['experiment'])
        idle = load('idle')['observed']
        self.assertEqual((idle['peak_gpu_pct'], idle['graphics_mhz']), (0, [210, 210]))
        self.assertGreater(idle['seconds'], 12)
        self.assertGreater(idle['counter_watts'], 7*idle['reported_watts'])
