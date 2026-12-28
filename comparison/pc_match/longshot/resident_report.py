"""Aggregate four matched blocks from a completed private resident experiment."""
from argparse import ArgumentParser
import json
from pathlib import Path
from statistics import median

from resident import ARMS, ORDER, audit, one_cpu, owner, read, require
from host_meter import interval


def interior(samples, guard_ns=500_000_000):
    """Sensitivity check for counter lag. Neither latency nor idle draw is fixed."""
    first = samples[0]['time_ns'] + guard_ns
    last = samples[-1]['time_ns'] - guard_ns
    middle = [r for r in samples if first <= r['time_ns'] <= last]
    if len(middle) < 3:
        return None
    measured = interval(middle[0], middle[-1])
    return {k: measured[k] for k in ('seconds', 'gpu_watts')}


def summary(root, expected):
    data = audit(root, expected)
    require(not data['validation'], 'validation cannot be used as timing')
    index = read(root / 'index.json')
    rows = index['runs']
    require([r['arm'] for r in rows] == sum(ORDER, []), 'wrong run order')

    def show(values):
        return {'median': median(values), 'range': [min(values), max(values)], 'rounds': values}

    summaries = {}
    for arm in ARMS:
        group = [r for r in rows if r['arm'] == arm]
        armdata = summaries[arm] = {}
        for section in ('all', 'probe', 'settled', 'settled_first_quarter', 'settled_last_quarter'):
            for stat in ('median_us', 'p95_us', 'max_us'):
                armdata[section+'_'+stat] = show([r['clocks'][section][stat] for r in group])
        armdata['elapsed_us_per_input'] = show([1e6*r['clocks']['worker_seconds']/r['clocks']['frames']
                                                for r in group])
        for key in ('dispatch_fraction', 'worker_fraction', 'shared_gpu_mj_per_input'):
            armdata[key] = show([r['power'][key] for r in group])
        for i, side in enumerate(('before', 'after')):
            armdata['above_'+side+'_mj_per_input'] = show(
                [r['power']['shared_gpu_above_idle_mj_per_input'][i] for r in group])
        for window in ('before', 'busy', 'after'):
            section = [r['power'][window] for r in group]
            trimmed = [interior(read(root / f'{i}-{arm}/samples.json')[window]) for i in range(len(group))]
            for key in ('seconds', 'gpu_watts'):
                armdata[window+'_interior_'+key] = (None if None in trimmed else show([s[key] for s in trimmed]))
            for key in ('seconds', 'gpu_watts', 'cpu_package_watts', 'cpu_busy_pct', 'submit_busy_pct'):
                values = [s[key] for s in section]
                armdata[window+'_'+key] = None if None in values else show(values)
            for key in ('graphics_mhz', 'temp_c', 'gpu_utilization_pct', 'graphics_count', 'compute_count'):
                limits = [s[key] for s in section]
                armdata[window+'_'+key] = None if None in limits else [min(x[0] for x in limits),
                                                                        max(x[1] for x in limits)]
        armdata['changed_clients'] = []
        armdata['unknown_clients'] = []
        for i, row in enumerate(group):
            for key in ('graphics_count', 'compute_count'):
                counts = [row['power'][w][key] for w in ('before', 'warm', 'busy', 'after')]
                if None in counts:
                    armdata['unknown_clients'].append([i, key])
                elif len({n for pair in counts for n in pair}) != 1:
                    armdata['changed_clients'].append([i, key])
        if arm in ARMS[:2]:
            armdata.update(crops=group[0]['crop_mask'].bit_count(), enhanced=group[0]['enhancements'][-1],
                           locked=data['controls'][arm]['trace'][-1][1])
    identity = data['preflight']
    # The driver can return monotonic cumulative energy while disagreeing
    # with its power sensor at idle. Preserve raw diagnostics, omit rankings.
    timing = {arm: {k: v for k, v in values.items() if k in ('dispatch', 'elapsed')}
              for arm, values in index['paired'].items()}
    return {'schema': 1, 'experiment': expected, 'validation': data['validated'], 'shadow': data['shadow'],
            'warm': data['warm'], 'cycles': data['cycles'], 'attributed': False, 'order': ORDER,
            'energy_validated': False,
            'idle_seconds': data['idle_seconds'], 'pilot': identity['pilot'], 'public': identity['candidate']['public'],
            'runtime': identity['runtime'], 'workers': identity['workers'], 'probes': identity['probe'],
            'streams': {k: data['controls'][k]['rgba'] for k in ARMS}, 'gpu': identity['gpu'],
            'build': identity['build'], 'paired': timing, 'arms': summaries}


if __name__ == '__main__':
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('output', type=Path)
    parser.add_argument('--index', required=True)
    args = parser.parse_args()
    one_cpu()
    owner(args.output)
    print(json.dumps(summary(args.output, args.index), allow_nan=False, sort_keys=True))
