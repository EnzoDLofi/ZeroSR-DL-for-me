"""Compare repeated provider traces, retaining object aliases and every non-timing field."""
import argparse
import hashlib
import json
import re
from pathlib import Path

from build import HERE, digest
from clips import parse_fsr, require
from repeat import ARMS
from scales import check_logs, meter

TIME = re.compile(r'^\[\d{4}-\d\d-\d\d \d\d:\d\d:\d\d\.\d{3} UTC\] ')
HANDLE = re.compile(r'\b(pipeline|layout|image|handle|view|output_view|game_image|model_constants_buffer|'
                    r'frame_constants_buffer|history|recurrent|reprojected)=(0x[0-9a-f]{8,16})\b')


def hash_lines(lines):
    return hashlib.sha256(('\n'.join(lines) + '\n').encode()).hexdigest()


def normalize(log):
    ids, lines = {}, []

    def ordinal(match):
        return match[1] + '=@' + str(ids.setdefault(match[2], len(ids)))

    for row in log.splitlines():
        text, n = TIME.subn('', row)
        require(n == 1, 'unexpected compatibility log format')
        lines.append(HANDLE.sub(ordinal, text))
    require(lines and ids, 'empty compatibility trace')
    return {'lines': len(lines), 'objects': len(ids), 'normalized_sha256': hash_lines(lines)}


def untimed(stdout, arm, timings):
    lines, observed = [], []
    for row in stdout.splitlines():
        items = row.split()
        if arm == 'zero-accum':
            require(len(items) in (5, 8) and items[0] == str(len(observed)), 'changed phase trace')
            observed.append(float(items.pop(4)))
        elif row.startswith('frame '):
            require(len(items) == 4 and items[1] == str(len(observed)), 'changed dispatch trace')
            observed.append(float(items.pop(2)))
        lines.append(' '.join(items))
    require(len(observed) == 24 and observed == timings, 'different dispatch times')
    return hash_lines(lines)


def compare(root, size, record):
    folder = root / size
    trial = root / ('meter-' + size)
    report = folder / 'report.json'
    require(digest(report) == record['report_sha256'], 'changed capture')
    data = json.loads(report.read_text())
    require(check_logs(folder, size, data)[1] == record['trace_sha256'] and
            meter(root, size, data)[1] == record['shared'], 'changed meter or worker logs')
    energy = json.loads((trial / 'shared_energy.json').read_text())
    outputs = {}
    for arm in ARMS:
        segment, = data['results'][arm]['segments']
        output = folder / (arm + '-stdout.txt')
        original = untimed(output.read_text(), arm, segment['gpu_us'])
        entry = outputs[arm] = {'untimed_sha256': original, 'stdout_sha256': [digest(output)],
                                'same_image': []}
        if arm == 'fsr4-rgss':
            trace = folder / (arm + '-fsr4.log')
            entry['log'] = normalize(trace.read_text())
            entry['log_sha256'] = [digest(trace)]
        runs = [run for run in energy['intervals'] if run['arm'] == arm]
        for i, run in enumerate(runs, 1):
            sub = trial / f'{arm}-{i}'
            out = sub / 'stdout.txt'
            require(run['repeat'] == i and untimed(out.read_text(), arm, run['dispatch_us']) == original,
                    'different labels, resets, configuration or decisions')
            entry['stdout_sha256'].append(digest(out))
            entry['same_image'].append(run['same_image'])
            if arm == 'fsr4-rgss':
                path = sub / 'fsr4.log'
                log = path.read_text()
                require(parse_fsr(log) == segment['model'] and normalize(log) == entry['log'],
                        'different sampled constants, resource bindings or passes')
                entry['log_sha256'].append(digest(path))
    return outputs


def main(args):
    proof = json.loads(args.receipt.read_text())
    result = {'schema': 1, 'source_sha256': digest(HERE / 'repeat_trace.py'),
              'receipt_sha256': digest(args.receipt), 'comparisons': {}}
    for size, record in proof['captures'].items():
        result['comparisons'][size] = compare(args.root, size, record)
    require(result['comparisons'], 'missing samples')
    with args.output.open('x') as out:
        json.dump(result, out, indent=2, sort_keys=True)
        out.write('\n')
    print('PASS equal non-timing traces', digest(args.output))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for field in ('root', 'receipt', 'output'):
        parser.add_argument(field, type=Path)
    main(parser.parse_args())
