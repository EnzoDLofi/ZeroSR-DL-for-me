"""Cross-check the matched residual diagnostic using a verified Cycles shot with supersampled truth."""
import argparse
import json
import os
import re
import resource
import shutil
import sys
import tempfile
from contextlib import ExitStack
from pathlib import Path

import numpy as np
from compare import isolated
from instrument import HERE, digest, require
from isolated import local, plain
from split import FRAMES, measure, one_cpu, print_results

sys.path.insert(0, str(HERE.parent))
from clips import RGSS, run_zero
from cycles_capture import CASES, read_case, restore
from streams import checked

ARMS = {'zero': 'zero-accum', 'dlss': 'dlss-rgss', 'fsr4': 'fsr4-rgss'}


def luma(image):
    return np.float32(.299)*image[..., 0]+np.float32(.587)*image[..., 1]+np.float32(.114)*image[..., 2]


def pairs(t, clip, flow, classes, ids):
    """Independently check the full-resolution pair masks. Mark mixed donors separately."""
    h, w = clip.oh, clip.ow
    y, x = np.ogrid[:h-1, :w-1]
    px = x+flow[t, :-1, :-1, 0].astype('f8')
    py = y+flow[t, :-1, :-1, 1].astype('f8')
    dx, dy = RGSS[t % 4]
    ix = (x+.5)/(w/clip.iw)+dx
    iy = (y+.5)/(h/clip.ih)+dy
    source = (ix >= 0) & (ix < clip.iw) & (iy >= 0) & (iy < clip.ih)
    inside = (px >= 0) & (px < w-1) & (py >= 0) & (py < h-1)
    y, x = np.nonzero(source & inside)
    u, v = px[y, x], py[y, x]

    def same(j, i):
        return (ids[t, y, x] == ids[t-1, j, i]) & (classes[t, y, x] == classes[t-1, j, i])

    matched = same((v+.5).astype('i'), (u+.5).astype('i'))
    left, top = u.astype('i'), v.astype('i')
    u, v = (u-left).astype('f'), (v-top).astype('f')
    pure = same(top, left)
    pure &= (u == 0) | same(top, left+1)
    pure &= (v == 0) | same(top+1, left)
    pure &= (u == 0) | (v == 0) | same(top+1, left+1)
    groups = {'pure': (y[pure], x[pure]), 'mixed': (y[matched & ~pure], x[matched & ~pure]),
              'id_changed': (y[~matched], x[~matched]), 'outside': np.nonzero(source & ~inside)}
    return tuple(a[matched] for a in (y, x, top, left, u, v)), groups, pure[matched]


def verify(source, clip, images):
    """Recompute raw residuals with NumPy, including checks against the current truth on unpaired pixels."""
    shape = (clip.frames, clip.oh, clip.ow)

    def stream(file, dtype, extra=()):
        return np.memmap(file, dtype, mode='r', shape=(*shape, *extra))

    flow = stream(source / 'flow.bin', '<f2', (2,))
    classes = stream(source / 'id.bin', 'u1')
    ids = stream(source / 'instance.u32', '<u4')
    truth = stream(source / 'truth.rgba', 'u1', (4,))
    displays = {k: stream(v, 'u1', (4,)) for k, v in images.items()}
    prior = {name: luma(video[7])-luma(truth[7]) for name, video in displays.items()}
    results = {}
    appearance = {name: {} for name in images}
    for t in FRAMES:
        (y, x, j, i, u, v), groups, pure = pairs(t, clip, flow, classes, ids)
        target = luma(truth[t])
        require(len(y) > 0 and len(y) == len(groups['pure'][0])+len(groups['mixed'][0]), 'invalid donors')
        for name, video in displays.items():
            display = luma(video[t])
            error = display-target
            before = prior[name]
            a = (1-u)*before[j, i]+u*before[j, i+1]
            b = (1-u)*before[j+1, i]+u*before[j+1, i+1]
            delta = np.abs(error[y, x]-((1-v)*a+v*b))
            edge = .5*(np.abs(display[y, x]-display[y, x+1])+np.abs(display[y, x]-display[y+1, x]))
            results[name, t] = (len(y), float(delta.sum(dtype='f8')), float(edge.sum(dtype='f8')),
                                int(np.count_nonzero(delta >= 16)))
            prior[name] = error
            if t < 16:
                continue
            for group, points in groups.items():
                a = np.abs(error[points])
                row = appearance[name].setdefault(group, {'n': 0, 'change': 0., 'over16': 0})
                row['n'] += len(a)
                row['change'] += float(a.sum(dtype='f8'))
                row['over16'] += int(np.count_nonzero(a >= 16))
                if group in ('pure', 'mixed'):
                    residual = delta[pure if group == 'pure' else ~pure]
                    require(len(residual) == len(a), 'mismatched footprint count')
                    row['residual_sum'] = row.get('residual_sum', 0.)+float(residual.sum(dtype='f8'))
                    row['residual16'] = row.get('residual16', 0)+int(np.count_nonzero(residual >= 16))
    for groups in appearance.values():
        for item in groups.values():
            n = item['n']
            total = item.pop('change')
            item['mae'] = total/n if n else None
            item['over16_ppm'] = 1e6*item['over16']/n if n else None
            if 'residual_sum' in item:
                error = item.pop('residual_sum')
                item['residual'] = error/n if n else None
                item['residual16_ppm'] = 1e6*item['residual16']/n if n else None
    return results, appearance


def run(a):
    one_cpu()
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    os.umask(0o077)
    for path in (a.cache, a.replay, a.output.parent, *(k for _, k in a.binary)):
        local(path)
        require(path.resolve() == path and (path == a.output.parent or not a.output.is_relative_to(path)),
                'use direct, separate paths')
    require(a.output.parent.stat().st_uid == os.getuid() and not a.output.parent.stat().st_mode & 0o077,
            'use a private owner-only output')
    require(a.cache.name == a.replay.name and a.cache.name in CASES, 'expected one Cycles case')
    require(shutil.disk_usage(a.output.parent).free >= (5 << 30) + (9 + len(a.binary))*(72 << 20), 'disk space')
    case = CASES[a.cache.name]
    clip = case.clip('rgss')
    record = plain(a.replay / 'report.json')
    proof = digest(record)
    data = json.loads(record.read_text())
    setup = argparse.Namespace(**case.settings(), cycles=a.cache)
    setup.engine = read_case(setup)
    require(setup.engine == data['engine'] and data['complete'] and data['settings']['scene'] == 'turbine' and
            data['reference'] == setup.engine['reference'], 'different Cycles shot or reference')
    options, = data['results']['zero-accum']['segments']
    require(options['temporal'] and options['grid'] == 'any' and options['sharp'] == 0 and
            not options['recenter_option'], 'expected default compositor')
    a.output.mkdir()
    paths, evidence = {}, {}
    with tempfile.TemporaryDirectory(dir=a.output) as temp, ExitStack() as stack:
        source = Path(temp)
        restore(setup, clip, source, True)
        require(clip.inspect(source) == data['sources']['rgss'][0]['files'], 'mismatched renderer inputs')

        def stream(tag):
            info = data['results'][tag]
            return stack.enter_context(checked(a.replay / (tag+'.rgba'), source / (tag+'.rgba'),
                                                info['sha256'], info.get('packed_sha256')))

        center = stream('zero-center')
        for name, tag in ARMS.items():
            paths[name] = stream(tag)
            evidence[name] = {'rgba_sha256': data['results'][tag]['sha256'],
                              'binary_sha256': data['build']['bin_sha256'][name]}
        for name, binary in a.binary:
            require(re.fullmatch('[a-z][a-z0-9_-]{0,24}', name) and name not in paths, 'invalid alias')
            sha = digest(plain(binary))

            def execute(out, args, program=binary):
                return isolated(out, [program, *args[1:]])

            output = a.output / name
            arm = run_zero(binary.parent, clip, source, output, True, execute=execute)
            require(digest(binary) == sha, 'binary changed')
            evidence[name] = {'rgba_sha256': arm['rgba_sha256'], 'binary_sha256': sha,
                              'locked': arm['locked_total'][-1]}
            paths[name] = plain(output / 'out.rgba')
        reference, appearance = verify(source, clip, paths)
        info = measure(a.output, source, center, paths, reference, evidence, proof, cycles=True)
        print('Vendor target', info['targets'], flush=True)
        print_results(info)
        cohort = None
        if a.minimum:
            lower = a.output / 'minimum'
            lower.mkdir()
            cohort = measure(lower, source, center, paths, reference, evidence, proof, cycles=True, minimum=True)
            require(all(cohort['arms'][name]['raw'] == arm['raw'] for name, arm in info['arms'].items()),
                    'changed outputs for common minimum')
            print('All-output target', cohort['targets'], flush=True)
            print_results(cohort)
        require(digest(record) == proof and all(digest(paths[k]) == v['rgba_sha256'] for k, v in evidence.items())
                and digest(center) == data['results']['zero-center']['sha256'] and
                info['truth'] == data['reference']['truth.rgba'], 'inputs changed')
        info.update(scene=a.cache.name, engine_sha256=setup.engine['index_sha256'], spatial=appearance,
                    minimum=cohort)
        with (a.output / 'split.json').open('x') as dst:
            json.dump(info, dst, indent=2, allow_nan=False)
            dst.write('\n')
        for name, _ in a.binary:
            if not a.retain:
                require(plain(paths[name]).stat().st_nlink == 1, 'unexpected file link')
                paths[name].unlink()
    print('PASS verified Cycles motion and contrast')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for field in ('cache', 'replay', 'output'):
        parser.add_argument(field, type=Path)
    parser.add_argument('--binary', nargs=2, action='append', default=[], metavar=('NAME', 'CHAIN'))
    parser.add_argument('--retain', action='store_true')
    parser.add_argument('--minimum', action='store_true', help='also fit against the lowest gradient in the set')
    args = parser.parse_args()
    args.binary = [(k, Path(p)) for k, p in args.binary]
    run(args)
