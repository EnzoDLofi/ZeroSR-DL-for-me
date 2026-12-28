"""Consistency checks for complete station studies and timing-independent scores."""
import math

from clips import require
from station import CASES, CONTROLS, PRIMARY

DIAGNOSTICS = {'zero-motion', 'flat-depth', 'neither', 'unmasked'}
VENDORS = ('dlss', 'fsr4')
ZERO = ('zero-accum', 'zero-center', 'zero-current')
TRUTH = {'truth.rgba', 'truth.rgb16f', 'id.bin', 'instance.u32', 'coverage.r8', 'flow.bin'}
SOURCE = {'in.rgba', 'depth.r32f', 'motion.rg16f', 'reactive.r8', 'ledger.txt', 'source.txt'}


def check_settings(name, data, wave):
    case = CASES[name]
    expected = dict(scene='station', seed=case.seed + 10007 * wave,
                    camera=case.camera, effect=case.effect, bias=case.bias, hud=case.hud,
                    input=[1280, 720], display=[1920, 1080], frames=24, fps=30, warm=12,
                    spp=256, resize=None, change=12)
    require(data['settings'] == expected, 'different station scenario ' + name)
    patterns = {'rgss', 'off', 'halton'} if name in PRIMARY else {'rgss', 'off'}
    require(set(data['sources']) == patterns and set(data['reference']) == TRUTH,
            'missing station input or reference ' + name)
    lod = {'0': 0., 'native': math.log2(2/3), 'amd': math.log2(2/3) - 1}[case.bias]
    for pattern in patterns:
        entry, = data['sources'][pattern]
        clip = dict(first=0, iw=1280, ih=720, ow=1920, oh=1080, frames=24,
                    fps=30, pattern=pattern, resets=[0, 12] if case.camera == 'cut' else [0])
        require(entry['clip'] == clip and entry['lod'] == lod and set(entry['files']) == SOURCE,
                'different label, layout or LOD ' + name)
    if name in ('station-pan', 'station-turn'):
        patterns.update(DIAGNOSTICS)
    expected_arms = {'native', *ZERO}
    expected_arms.update(v + '-' + p for v in VENDORS for p in patterns)
    require(set(data['results']) == expected_arms, 'missing or extra arms ' + name)


def check_controls(runs):
    """These are identities in the capture protocol, not quality expectations."""
    base = runs['station-pan']
    for suffix in ('shifted', 'post', 'grain', 'soft', 'taa', 'native', 'amd'):
        other = runs['pan-' + suffix]
        require(base['reference'] == other['reference'], 'different reference for ' + suffix)
        require(base['sources']['rgss'][0]['files']['in.rgba'] !=
                other['sources']['rgss'][0]['files']['in.rgba'], 'unchanged image for ' + suffix)
    require(runs['pan-hidden']['sources'] == runs['pan-post']['sources'], 'post inputs differ')
    require(runs['pan-shifted']['sources']['off'] == base['sources']['off'],
            'fixed and shifted UI differ without jitter')
    for suffix in ('glass', 'sparks'):
        other = runs['pan-' + suffix]
        require(base['reference']['truth.rgba'] != other['reference']['truth.rgba'],
                'transparent effect missing ' + suffix)
        for pattern in ('rgss', 'off'):
            a = base['sources'][pattern][0]['files']
            b = other['sources'][pattern][0]['files']
            for f in SOURCE - {'in.rgba', 'reactive.r8'}:
                require(a[f] == b[f], 'transparent layer changed ' + f)
            require(a['reactive.r8'] != b['reactive.r8'], 'unchanged reactive mask ' + suffix)


def validate(runs, wave):
    require(set(runs) in (set(PRIMARY), set(CASES)), 'expected six paths and optionally all controls')
    for name, data in runs.items():
        check_settings(name, data, wave)
    check_arms(runs)
    if set(CONTROLS) <= set(runs):
        check_controls(runs)


def check_arms(runs):
    """Controls shared by the 24-frame station and Cycles suites."""
    first = next(iter(runs.values()))
    vendors = {}
    for data in runs.values():
        require('previous_report_sha256' not in data, 'use ordinary summarization for Zero-only replays')
        for key in ('build', 'textures', 'driver'):
            require(data[key] == first[key], 'mixed replay ' + key)
        for arm, result in data['results'].items():
            require(len(result['per_frame']) == 24, 'incomplete timeline')
            if arm == 'native':
                continue
            require(('before_hud_sha256' in result) == (data['settings']['hud'] == 'post'),
                    'post composition mismatch')
            segment, = result['segments']
            if arm in ZERO:
                require(segment['sharp'] == 0 and segment['grid'] == 'any' and
                        segment['temporal'] == (arm == 'zero-accum'), 'different Zero controls')
                require(segment['recenter_option'] == first['results'][arm]['segments'][0]['recenter_option'],
                        'mixed Zero options')
                continue
            vendor, mode = arm.split('-', 1)
            provider = (segment['gpu'], segment['provider'], segment['library']['binary_sha256'])
            require(vendors.setdefault(vendor, provider) == provider, 'mixed integrated providers')
            signal = mode if mode in DIAGNOSTICS else 'all'
            require(segment['signals'] == f'{signal} reactive {int(signal != "unmasked")}',
                    'missing vendor signals ' + arm)


def windows(runs):
    """Pre-lock, early-locked, first post-cut and remaining settled intervals."""
    for name, data in runs.items():
        for arm, result in data['results'].items():
            counts = None
            if arm == 'zero-accum':
                counts = [0, *result['segments'][0]['locked_total']]
            for lo, hi in ((0, 7), (7, 12), (12, 13), (13, 16), (16, 24)):
                rows = result['per_frame'][lo:hi]
                n = sum(r['pixels'] for r in rows)
                mse = sum(r['pixels'] * r['rgb_rmse'] ** 2 for r in rows) / n
                mae = sum(r['pixels'] * r['mae'] for r in rows) / n
                ppm = 1e6 * sum(r['severe'] for r in rows) / n
                tracked = sum(r['tracked'] for r in rows)
                sq = sum(r['tracked'] * (r['flicker'] or 0.) ** 2 for r in rows)
                yield [name, arm, lo, hi - 1, mae, 10 * math.log10(255**2 / mse) if mse else None,
                       ppm, tracked, math.sqrt(sq / tracked) if tracked else None,
                       counts[hi] - counts[lo] if counts else None]
