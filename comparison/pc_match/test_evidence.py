"""Check compact engine and controller evidence with no renderer, SDK or GPU."""
import csv
import json
import unittest

from build import HERE, digest
from adapter_replay import captures
from controllers import QUALITY
from cycles_capture import CASES, CENTERS, PATTERNS, check_engine
from host_meter import interval
from phase import ARMS, EXTRA, HEADER
from repeat import schedule
from station import PRIMARY
from validation import SIZES as VALIDATION_SIZES
from transition_validate import JOBS, plan
from transition_summary import windows
from transitions import CASES as TRANSITIONS, SCHEDULES

EVIDENCE = HERE / 'evidence'
TURBINE = EVIDENCE / 'turbine'
PAN = EVIDENCE / 'cycles' / 'station-pan'
CONTROLLERS = EVIDENCE / 'controllers'


def load(path):
    return json.loads(path.read_text())


def rows(path):
    with path.open(newline='') as file:
        return list(csv.DictReader(file))


def index(path, *keys):
    source = rows(path)
    data = {tuple(row[key] for key in keys): row for row in source}
    if len(source) != len(data):
        raise ValueError('duplicate evidence key in ' + str(path))
    return data


class Evidence(unittest.TestCase):
    def test_continuous_resize(self):
        folder = EVIDENCE / 'transitions'
        study = load(folder / 'provenance.json')
        quality = index(folder / 'quality.csv', 'case', 'arm', 'window')
        control = load(folder / 'validation.json')
        self.assertEqual(set(study['outputs']), set(TRANSITIONS))
        self.assertEqual(study['quality_sha256'], digest(folder / 'quality.csv'))
        self.assertEqual(study['scale_sha256'], digest(EVIDENCE / 'scales/provenance.json'))
        self.assertEqual(study['schedules'], SCHEDULES)
        self.assertEqual(len(quality), 314)
        self.assertEqual(sum(map(len, study['outputs'].values())), 58)
        self.assertEqual(control['workers'], {k: v for k, v in study['build'].items() if k.endswith('-drs')})
        self.assertEqual(control['libraries'], {k: v['binary'] for k, v in study['providers'].items()})
        checks = control['checks']
        self.assertEqual(len(checks), 12)
        self.assertEqual(sum(v['frames'] for v in checks.values()), 168)
        for case, pattern in JOBS:
            slots, _, workers = plan(case, pattern)
            for worker in workers:
                item = checks[f'{case}-{pattern}-{worker}']
                self.assertEqual((item['frames'], item['alerts']), (len(slots), 0))
        for case, groups in study['outputs'].items():
            for arm in groups:
                for name, group in windows(case, arm):
                    self.assertEqual(int(quality[case, arm, name]['frames']), len(group))
        for case in ('fixed', 'exposure'):
            for name in ('dlss', 'fsr4'):
                key = f'fixed-{name}-rgss'
                output = study['outputs'][case]
                self.assertEqual(output[key], output[key + '-auto'])
        fixed = study['outputs']['fixed']
        self.assertEqual(fixed['fixed-fsr4-rgss'], fixed['fixed-fsr4-rgss-unit-fov'])
        self.assertEqual(study['reference']['odd'], study['reference']['half'])
        self.assertEqual(study['reference']['odd'], study['reference']['fixed'])
        self.assertEqual(quality['drs', 'fast-zero-rgss', '0-47']['locked'], '0')
        self.assertEqual(quality['drs', 'hold-zero-rgss', '0-47']['locked'], '17')

    def test_archived_ngx_repeats(self):
        folder = EVIDENCE / 'adapters'
        replay = index(folder / 'replays.csv', 'case')
        meta = load(folder / 'checks.json')['adapter']['dlss']
        self.assertEqual({n: sha for n, _, _, sha in captures(HERE)},
                         {r['case']: r['report'] for r in replay.values()})
        self.assertEqual(len(replay), 45)
        self.assertEqual(sum(int(r['frames']) for r in replay.values()), 1088)
        self.assertEqual({r['worker'] for r in replay.values()}, {meta['current']['bin_sha256']})
        self.assertEqual(len({r['runtime'] for r in replay.values()}), 1)
        historical = {r['historical_worker'] for r in replay.values()}
        self.assertEqual(len(historical), 1)
        self.assertNotIn(meta['before']['bin_sha256'], historical)
        changed = {n for (n,), r in replay.items() if r['archive'] != r['current']}
        self.assertEqual(changed, {'station-station-brake', 'world-pan-odd',
                                   'fullhd-1280x720', 'fullhd-960x540'})
        variations = index(folder / 'variations.csv', 'case', 'repeat')
        self.assertEqual(set(variations), {(n, str(k)) for n in changed for k in range(1, 5)})
        for (name, seq), row in variations.items():
            self.assertEqual(row['worker'], 'current' if int(seq) % 2 else 'archived')
            self.assertEqual(row['comparison'], 'archive' if name.startswith('fullhd') else 'first')
            self.assertEqual(int(row['pixels']), 1920 * 1080 * 24)
            self.assertEqual(row['alpha_changed'], '0')
            self.assertLess(abs(float(row['delta_psnr'])), .0008)
            self.assertLess(abs(float(row['delta_flicker'])), .0005)
            if name != 'fullhd-960x540' or seq != '2':
                self.assertEqual(row['rgba'], replay[name,]['current'])
                self.assertLessEqual(int(row['severe']), 44)
            else:
                self.assertEqual((int(row['max_rgb']), int(row['severe'])), (146, 53))

    def test_provider_sync(self):
        folder = EVIDENCE / 'adapters'
        meta = load(folder / 'checks.json')
        report = load(folder / 'validation.json')
        self.assertEqual(meta['validation'], digest(folder / 'validation.json'))
        self.assertFalse(report['clean'])
        keys = {(version, name, size) for version in ('before', 'current')
                for name in ('dlss', 'fsr4') for size in VALIDATION_SIZES}
        for row in report['rows']:
            name, version, size = row['provider'], row['build'], tuple(row['size'])
            keys.remove((version, name, size))
            self.assertEqual(row['binary'], meta['adapter'][name][version]['bin_sha256'])
            internal = 2 if name == 'dlss' and size[0]*2 == size[2] else 0
            external = 4 if name == 'dlss' and not internal and version == 'before' else 0
            self.assertEqual(row['clear_after_unlabelled_barrier'], external)
            self.assertEqual(row['clear_after_ngx_barrier'], internal)
            self.assertEqual(row['alerts'], internal + external)
            self.assertEqual(row['clean'], not (internal + external))
        self.assertFalse(keys)
        for name in ('dlss', 'fsr4'):
            a, b, opposite = meta['probe'][name]
            self.assertEqual(a, b)
            self.assertNotEqual(a['rgba_sha256'], opposite['rgba_sha256'])
            self.assertEqual(meta['pilot'][name], {'match': True, 'repeats': 2})

    def test_controller_images_and_scores(self):
        previous = {}
        for suite, cases in [('station', PRIMARY), ('turbine', CASES)]:
            folder = CONTROLLERS / suite
            source = EVIDENCE / suite / 'provenance.json'
            manifest = load(folder / 'comparison.json')
            self.assertEqual(manifest['predecessor_index_sha256'], digest(source))
            for name in ('quality.csv', 'cycles.csv', 'windows.csv'):
                self.assertEqual(manifest['tables'][name], digest(folder / name))
            table = index(folder / 'quality.csv', 'case', 'controller', 'window')
            baseline = index(source.parent / 'quality.csv', 'case', 'arm')
            labels = {'control', 'r6', 'refit'}
            if suite == 'turbine':
                labels.add('preview')
                preview = manifest['controllers']['preview']
                self.assertTrue(preview['options']['recenter_option'])
                self.assertEqual(preview['zero_sha256'], manifest['controllers']['control']['zero_sha256'])
            self.assertEqual(len(table), len(cases) * len(labels) * 2)
            self.assertEqual(set(manifest['controllers']), labels)
            timed = index(folder / 'windows.csv', 'case', 'controller', 'first')
            self.assertEqual(len(timed), len(cases) * len(labels) * 5)
            start = index(source.parent / 'windows.csv', 'case', 'arm', 'first')
            for label, model in manifest['controllers'].items():
                identity = model['zero_sha256']
                self.assertEqual(previous.setdefault(label, identity), identity)
                self.assertEqual(set(model['captures']), set(cases))
            for case in cases:
                old = load(source)['captures'][case]
                control = manifest['controllers']['control']['captures'][case]
                self.assertEqual(control['image_sha256'], old['results']['zero-accum'])
                for first in ('0', '7', '12', '13', '16'):
                    original = start[case, 'zero-accum', first]
                    interval_row = timed[case, 'control', first]
                    for field in ('mae', 'psnr', 'severe_ppm', 'tracked', 'flicker', 'locked'):
                        self.assertEqual(interval_row[field], original[field])
                measured = table[case, 'control', 'settled']
                for field in QUALITY:
                    self.assertEqual(measured[field], baseline[case, 'zero-accum'][field])
                    self.assertEqual(measured['delta_' + field], '0')

    def test_pan_and_full_comparisons(self):
        pan = load(PAN / 'phase.json')
        self.assertEqual(pan['table_sha256'], digest(PAN / 'cycles.csv'))
        primary = load(EVIDENCE / 'station' / 'provenance.json')['captures']['station-pan']
        self.assertEqual(pan['report_sha256'], primary['report_sha256'])
        for method in ARMS:
            self.assertEqual(pan['images'][method], primary['results'][method])
        station = load(CONTROLLERS / 'station' / 'comparison.json')
        refit = station['controllers']['refit']['captures']['station-pan']
        self.assertEqual(pan['images']['candidate'], refit['image_sha256'])
        for suite, cases in [('station', ['station-pan']), ('turbine', CASES)]:
            folder = CONTROLLERS / suite
            audit = load(folder / 'comparison.json')
            self.assertEqual(audit['phase_sha256'], pan['build']['bin_sha256']['phase'])
            scored = index(folder / 'cycles.csv', 'case', 'controller', 'group', 'contrast')
            data = rows(PAN / 'cycles.csv' if suite == 'station' else TURBINE / 'cycles.csv')
            expected = {*ARMS, 'candidate'} if suite == 'station' else {*ARMS, *EXTRA}
            self.assertEqual(len(data), len(cases) * len(expected) * 13 * 2)
            self.assertEqual({row['arm'] for row in data}, expected)
            for row in data:
                case = row.get('case', 'station-pan')
                label = 'refit' if row['arm'] == 'candidate' else 'control'
                target = scored[case, label, row['group'], row['contrast']]
                for field in ('tracks', 'endpoint_pixels'):
                    self.assertEqual(row[field], target[field])
                if row['arm'] in ('candidate', 'zero-accum'):
                    for field in HEADER[1:]:
                        self.assertEqual(row[field], target[field])

    def test_renderer_inputs_and_native_output(self):
        provenance = load(TURBINE / 'provenance.json')
        self.assertEqual(set(provenance['captures']), set(CASES))
        self.assertEqual(len(provenance['builds']), 1)
        self.assertEqual(len(provenance['libraries']), 2)
        for name, case in CASES.items():
            record = provenance['captures'][name]
            engine = record['engine']
            self.assertEqual(engine['settings'], case.settings())
            for proof in engine['proofs'].values():
                check_engine(proof, case.frames)
            self.assertEqual(record['reference'], engine['reference'])
            self.assertEqual(record['results']['native'], engine['native']['truth.rgba'])
            for field in CENTERS:
                self.assertEqual(engine['native'][field], engine['reference'][field])
            for pattern in PATTERNS:
                entry, = record['sources'][pattern]
                self.assertEqual(entry['files'], engine['sources'][pattern])

    def test_unscored_walk_preflight(self):
        first = load(TURBINE / 'walk-preflight.json')
        provenance = load(TURBINE / 'provenance.json')
        record = provenance['captures']['turbine-walk']
        for method in ('dlss', 'fsr4'):
            trace = first[method]
            arm = method + '-rgss'
            self.assertEqual(trace['rgba_sha256'], record['results'][arm])
            library = provenance['libraries'][trace['library']['binary_sha256']]
            for key in ('gpu', 'provider', 'library'):
                self.assertEqual(trace[key], library[key])
            context, = record['vendor_contexts'][arm]
            for key, value in context.items():
                self.assertEqual(trace[key], value)
        for method in ('zero-accum', 'control-chain'):
            self.assertEqual(first[method]['rgba_sha256'], record['results']['zero-accum'])

    def test_repeats_and_energy_boundaries(self):
        audit = load(TURBINE / 'shared_energy.json')
        record = load(TURBINE / 'provenance.json')['captures']['turbine-pan']
        self.assertTrue(audit['complete'])
        self.assertFalse(audit['attributed'])
        self.assertEqual(audit['report_sha256'], record['report_sha256'])
        expected = list(schedule(3, True))
        observed = [(r['arm'], r['repeat']) for r in audit['intervals']]
        self.assertEqual(expected, observed)
        table = index(TURBINE / 'repeats.csv', 'arm', 'repeat')
        self.assertEqual(len(expected), len(table))
        for item in audit['intervals']:
            row = table[item['arm'], str(item['repeat'])]
            self.assertEqual(row['repeat_sha256'], item['observed_sha256'])
            self.assertEqual(row['original_sha256'], record['results'][item['arm']])
            self.assertEqual(item['same_image'], row['original_sha256'] == row['repeat_sha256'])
            self.assertEqual(len(item['dispatch_us']), 24)
            self.assertLessEqual(item['replay_and_validation_ns'] / 1e9, item['seconds'])
            for k, value in interval(item['before'], item['after']).items():
                self.assertEqual(item[k], value)


if __name__ == '__main__':
    unittest.main()
