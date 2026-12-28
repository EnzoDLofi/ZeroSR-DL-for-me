"""No NVML library, CPU counter or elevated access is needed for these checks."""
import unittest
from copy import deepcopy

from host_meter import interval
from repeat import ARMS, schedule


class MeterTests(unittest.TestCase):
    def setUp(self):
        self.start = {'time_ns': 1000, 'gpu_index': 0, 'gpu_name': 'test', 'gpu_mj': 5,
                      'packages': {'package-0': [500000, 2000000]}}
        self.stop = deepcopy(self.start)
        self.stop.update(time_ns=2000001000, gpu_mj=11005)
        self.stop['packages']['package-0'][0] += 1000000

    def test_units(self):
        data = interval(self.start, self.stop)
        self.assertEqual(data['gpu_joules'], 11)
        self.assertEqual(data['gpu_watts'], 5.5)
        self.assertEqual(data['cpu_package_joules'], 1)
        self.assertEqual(data['cpu_package_watts'], .5)
        self.stop['packages'] = {}
        self.assertIsNone(interval(self.start, self.stop)['cpu_package_watts'])

    def test_reset_or_wrap(self):
        self.start['packages']['package-0'][0] = 1990000
        self.stop['packages']['package-0'][0] = 10000
        self.assertEqual(interval(self.start, self.stop)['cpu_package_joules'], .02)
        self.stop['packages']['package-0'][0] = 700000
        with self.assertRaisesRegex(ValueError, 'CPU package counter reset'):
            interval(self.start, self.stop)
        self.stop['gpu_mj'] = 0
        with self.assertRaisesRegex(ValueError, 'GPU energy counter reset'):
            interval(self.start, self.stop)
        self.stop['gpu_index'] = 1
        with self.assertRaisesRegex(ValueError, 'changed energy device'):
            interval(self.start, self.stop)
        self.stop['time_ns'] = 0
        with self.assertRaisesRegex(ValueError, 'empty meter interval'):
            interval(self.start, self.stop)

    def test_order(self):
        for n in (1, 2, 3, 7):
            ordinary = list(schedule(n, False))
            balanced = list(schedule(n, True))
            self.assertEqual(sorted(ordinary), sorted(balanced))
            self.assertEqual(len(balanced), len(ARMS) * n)
        turns = list(schedule(3, True))
        for order in range(3):
            self.assertEqual({name for name, _ in turns[order::3]}, set(ARMS))


if __name__ == '__main__':
    unittest.main()
