"""Compare two telemetry signals over identical worker brackets, entirely offline."""
from argparse import ArgumentParser
from bisect import bisect_right
import json
from pathlib import Path
from statistics import median

from resident import ARMS, audit, digest, one_cpu, owner, plain, read, require


def compare(samples, low, high):
    """Interpolate at counter boundaries and integrate the reported power readings."""
    stamps = [s['time_ns'] for s in samples]
    require(stamps[0] <= low < high <= stamps[-1], 'missing power coverage')
    left, right = bisect_right(stamps, low)-1, min(len(stamps)-1, bisect_right(stamps, high))
    points = samples[left:right+1]
    pairs = list(zip(points, points[1:]))
    require(all(0 < b['time_ns']-a['time_ns'] <= 750_000_000 and b['gpu_mj'] >= a['gpu_mj']
                for a, b in pairs), 'gapped or reset power trace')
    energy = integrated = 0
    for a, b in pairs:
        start = max(low, a['time_ns'])
        end = min(high, b['time_ns'])
        span = b['time_ns']-a['time_ns']
        at = (start+end)/2
        mw = a['gpu_mw'] + (at-a['time_ns'])/span*(b['gpu_mw']-a['gpu_mw'])
        integrated += mw*(end-start)/1e9
        energy += (end-start)/span*(b['gpu_mj']-a['gpu_mj'])
    seconds = (high-low)/1e9
    return dict(sensor_watts=integrated/(1000*seconds), counter_watts=energy/(1000*seconds),
                seconds=seconds, samples=sum(low <= p['time_ns'] <= high for p in points))


def summarize(root, index, path, expected):
    owner(root)
    require(digest(plain(path)) == expected, 'different power trace')
    proof = audit(root, index)
    require(not proof['validation'], 'invalid experiment')
    info, *data, end = [json.loads(s) for s in path.read_text().splitlines()]
    require(info['device'] == proof['preflight']['gpu'] and info['sensor'] == 'nvmlDeviceGetPowerUsage'
            and info['attributed'] is False and end == {'finished': True, 'index': index}, 'unmatched trace')
    require(len(data) >= 3 and all(s['gpu_mw'] >= 0 and s['gpu_mj'] >= 0 for s in data) and
            all(a['time_ns'] < b['time_ns'] for a, b in zip(data, data[1:])), 'invalid sensor stream')
    result = {}
    for arm in ARMS:
        phases = result[arm] = {}
        controls = [read(root / f'{i}-{arm}/samples.json') for i in range(4)]
        for label in ('before', 'busy', 'after'):
            rounds = []
            for rows in controls:
                opening, closing = rows[label][0], rows[label][-1]
                require(opening['driver'] == info['driver'], 'changed driver')
                item = compare(data, opening['time_ns'], closing['time_ns'])
                item['worker_counter_watts'] = (closing['gpu_mj']-opening['gpu_mj'])/(1000*item['seconds'])
                rounds.append(item)
            phases[label] = {'rounds': rounds, 'median': {k: median(r[k] for r in rounds) for k in rounds[0]}}
    return {'meter': expected, 'index': index, 'attributed': False, 'arms': result}


if __name__ == '__main__':
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('experiment', type=Path)
    parser.add_argument('trace', type=Path)
    parser.add_argument('--index', required=True)
    parser.add_argument('--meter', required=True)
    args = parser.parse_args()
    one_cpu()
    data = summarize(args.experiment, args.index, args.trace, args.meter)
    print(json.dumps(data, allow_nan=False, sort_keys=True))
