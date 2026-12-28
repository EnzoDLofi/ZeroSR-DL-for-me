#!/usr/bin/env python3
"""Compare fixed Zero controllers on the same complete paths and surface tracks."""
from argparse import ArgumentParser, ArgumentTypeError
import json
from pathlib import Path
import re

from build import HERE, digest
from clips import require
from phase import HEADER
from station_checks import windows
from summarize import write_table

QUALITY = ('mae', 'psnr', 'flicker', 'severe_ppm', 'detail', 'lost_fraction',
           'linear_rmse', 'matched_luma_rmse', 'matched_hf_rmse')
DIFFERENCES = ('ac_rms', 'period4_rms', 'recurring_ppm', 'cross_cycle_codes2')


def variant(value):
    label, sep, path = value.partition('=')
    if not (sep and path and re.fullmatch(r'[\w-]+', label) and label != 'control'):
        raise ArgumentTypeError('expected unique NAME=PATH')
    return label, Path(path)


def compare_input(record, prior, is_control):
    require(record['complete'] and record['previous_report_sha256'] == prior['report_sha256'],
            'different controller predecessor')
    for key in ('settings', 'textures', 'reference', 'engine'):
        require(record.get(key) == prior.get(key), 'different capture ' + key)
    require(record['sources']['rgss'] == prior['sources']['rgss'], 'different controller input')
    result = record['results']['zero-accum']
    if is_control:
        require(result['sha256'] == prior['results']['zero-accum'], 'control differs from original image')
    segment, = result['segments']
    require(segment['temporal'] and segment['provider'] == 'ZeroSR chain_replay', 'wrong controller')
    return result, {k: segment[k] for k in ('grid', 'sharp', 'recenter_option')}


def cycle_rows(result):
    indexed = {}
    for row in result['cycles']:
        fields = dict(zip(HEADER, row, strict=True))
        key = fields['group'], fields['contrast']
        require(fields['arm'] == 'zero-accum' and key not in indexed, 'invalid cycle row')
        indexed[key] = fields
    require(('all', 'raw') in indexed, 'missing raw phase data')
    return indexed


def delta(a, b):
    return a - b if None not in (a, b) else None


def compare(args):
    index = json.loads(args.previous.read_text())
    variants = {'control': args.control, **dict(args.variant)}
    require(len(variants) == len(args.variant) + 1, 'duplicate controller name')
    audit = dict(schema=1, comparator_sha256=digest(HERE / 'controllers.py'),
                 predecessor_index_sha256=digest(args.previous), controllers={}, tables={})
    quality, cycles, intervals, controls = [], [], [], {}
    cases = None
    for label, folder in variants.items():
        names = [name for name, _ in json.loads((folder / 'commands.json').read_text())]
        require(names and len(names) == len(set(names)), 'missing or duplicate controller cases')
        if cases is None:
            cases = names
        require(set(cases) == set(names), 'different controller cases')
        model = audit['controllers'][label] = {'captures': {}}
        for name in cases:
            prior = index['captures'][name]
            path = folder / name / 'report.json'
            record = json.loads(path.read_text())
            result, settings = compare_input(record, prior, label == 'control')
            build = record['build']
            scoring = build.get('scoring_bin_sha256', build['bin_sha256'])
            require(scoring['metrics'] == index['builds'][prior['zero']]['bin_sha256']['metrics'],
                    'different quality scorer')
            for key, value in [('phase_sha256', result['phase_sha256']), ('driver', record['driver'])]:
                require(audit.setdefault(key, value) == value, 'mixed controller ' + key)
            for key, value in [('zero_sha256', build['bin_sha256']['zero']), ('options', settings)]:
                require(model.setdefault(key, value) == value, 'changed controller ' + key)
            model['captures'][name] = dict(report_sha256=digest(path), image_sha256=result['sha256'])
            indexed = cycle_rows(result)
            if label == 'control':
                controls[name] = result, indexed, settings
            base, frame_groups, options = controls[name]
            require(all(options[k] == settings[k] for k in ('grid', 'sharp')), 'different spatial settings')
            require(indexed.keys() == frame_groups.keys(), 'different controller cycle sets')
            require(len(result['per_frame']) == 24 and len(result['segments'][0]['locked_total']) == 24,
                    'incomplete controller timeline')
            track = {name: {'results': {'zero-accum': result}}}
            intervals.extend([case, label, *row] for case, _, *row in windows(track))
            for window in ('whole', 'settled'):
                s, b = result[window], base[window]
                require(s['pixels'] == b['pixels'] and s['tracked'] == b['tracked'], 'different scored support')
                quality.append([name, label, window, result['segments'][0]['locked_total'][-1],
                                *[s[k] for k in QUALITY], *[delta(s[k], b[k]) for k in QUALITY]])
            for key, row in indexed.items():
                baseline = frame_groups[key]
                require(row['tracks'] == baseline['tracks'] and row['endpoint_pixels'] == baseline['endpoint_pixels'],
                        'different registered support')
                cycles.append([name, label, *[row[k] for k in HEADER[1:]],
                               *[delta(row[k], baseline[k]) for k in DIFFERENCES]])
    args.output.mkdir(mode=0o700)
    write_table(args.output / 'quality.csv',
                ['case', 'controller', 'window', 'locked_24', *QUALITY, *['delta_' + k for k in QUALITY]], quality)
    write_table(args.output / 'cycles.csv',
                ['case', 'controller', *HEADER[1:], *['delta_' + k for k in DIFFERENCES]], cycles)
    write_table(args.output / 'windows.csv',
                ['case', 'controller', 'first', 'last', 'mae', 'psnr', 'severe_ppm', 'tracked',
                 'flicker', 'locked'], intervals)
    for name in ('quality.csv', 'cycles.csv', 'windows.csv'):
        audit['tables'][name] = digest(args.output / name)
    (args.output / 'comparison.json').write_text(json.dumps(audit, indent=2, sort_keys=True) + '\n')


if __name__ == '__main__':
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('previous', type=Path, help='original matched provenance.json')
    parser.add_argument('output', type=Path, help='new comparison directory')
    parser.add_argument('control', type=Path, help='identity-control replay with complete-track cycles')
    parser.add_argument('variant', nargs='+', type=variant, help='NAME=PATH for each candidate replay')
    compare(parser.parse_args())
