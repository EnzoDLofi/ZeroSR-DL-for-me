"""Extract an independent control for the smooth gradient or detail gate correction."""

from argparse import ArgumentParser
import csv
import json
from pathlib import Path

from build import digest
from clips import load_build, require
from path_check import ARCHIVE, same_result
from post_mode import usage


REVISION = '8018a90780eeef26016cb5be65f2040e62ead906'
COMPOSITOR = '779579cc787c1f6a1f0d65036368eabdcca788e08c0e54c2cf4f90f664734fab'
WORKER = '675757c8b741d6d8b54ec1c1aaa863ef06bdb01f32aa2eb591e959a23709cfd6'
BUILDS = {
    'gradient': (REVISION, COMPOSITOR, WORKER),
    'precision': ('6a5cd43495ab05d4247796b3e8b9974bd27db1cb',
                  '2e710348a7a3ccc23f39132ac64cb87f7d12b26069045eb048725adec11abcf0',
                  'ffbf74b268c2e76779313e1ca369531639dedf0b1426828b0abeb055ec0a5f7e'),
}
ARMS = ('zero-center', 'zero-current', 'zero-accum')
FIELDS = ('psnr', 'flicker', 'severe_ppm', 'matched_luma_rmse', 'matched_hf_rmse', 'lost_fraction')


def read(path):
    return json.loads(path.read_text())


def item(image, quality):
    # Keep the precision reported by each suite. Zero flicker on a
    # stationary target is a valid measurement.
    return dict(display=image, quality={k: str(quality[k]) for k in FIELDS})


def generate(root, name='gradient'):
    revision, compositor, worker = BUILDS[name]
    build = load_build(root / 'worker')
    require(build['source_sha256']['zero']['compositor'] == compositor and
            build['bin_sha256']['zero'] == worker and build['zero_options'] == ['recenter'],
            f'wrong {name} control build')
    station = root / 'station'
    original = ARCHIVE / 'provenance.json'
    ref = read(original)['captures']
    run = read(station / 'report.json')
    require(run['complete'] and run['build'] == build and run['station'] == digest(original)
            and run['table'] == digest(station / 'quality.csv') and run['cases'].keys() == ref.keys(),
            'wrong station control')
    with (station / 'quality.csv').open() as stream:
        rows = list(csv.DictReader(stream))
    table = {(r['case'], r['arm']): r for r in rows}
    require(len(rows) == len(table) == len(ref) * len(ARMS), 'incomplete controls')
    captured = {}
    for scene, arms in run['cases'].items():
        captured[scene] = {}
        for k in ARMS:
            out, score = arms[k], table[scene, k]
            if k != 'zero-current':
                same_result(out['fixed'], out['indexed'])
            require(out['display'] == score['display'] and 'post_motion_sources' not in out,
                    'different display or enabled motion')
            captured[scene][k] = item(out['display'], score)

    prior = ARCHIVE.parent / 'turbine/provenance.json'
    for scene, old in read(prior)['captures'].items():
        base = root / 'engine' / scene
        trial = read(base / 'report.json')
        require(scene not in captured and trial['complete'] and trial['build'] == build and
                trial['previous_report_sha256'] == old['report_sha256'] and
                all(trial[k] == old[k] for k in ('engine', 'reference', 'settings')) and
                all(trial['sources'][k] == old['sources'][k] for k in ('off', 'rgss')),
                'wrong engine control')
        captured[scene] = {}
        for k in ARMS:
            usage(base / (k + '-stderr.txt'), False, 24, temporal=k == 'zero-accum')
            result = trial['results'][k]
            captured[scene][k] = item(result['sha256'], result['settled'])
    return dict(revision=revision, worker=worker, compositor=compositor,
                station=digest(original), turbine=digest(prior), captures=captured)


if __name__ == '__main__':
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('folder', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--control', choices=BUILDS, default='gradient')
    args = parser.parse_args()
    control = generate(args.folder, args.control)
    with args.output.open('x') as f:
        json.dump(control, f, indent=2, sort_keys=True, allow_nan=False)
        f.write('\n')
    print(digest(args.output))
