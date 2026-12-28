#!/usr/bin/env python3
"""Positive and negative controls before scoring a real matched clip."""
from argparse import ArgumentParser
import json
from pathlib import Path
import numpy as np

from clips import Clip, load_build, require, run_vendor, run_zero


def chart(x, y):
    """RGB code-value sinusoids, straight steps and three large flat patches."""
    rgb = np.stack([122 + 82 * np.sin(.61 * x + .37 * y), 60 + 136 * ((x + .35 * y) % 13 < 4),
                    111 + 80 * np.cos(.41 * x - .56 * y), np.full_like(x, 255)], axis=-1)
    for k, color in enumerate(((42, 88, 134), (70, 168, 45), (232, 91, 49))):
        rgb[(y < 70) & (x >= k * 200 + 20) & (x < k * 200 + 195), :3] = color
    return rgb.round().astype('u1')


def generate(folder, clip):
    folder.mkdir()
    clip.write(folder)
    x, y = np.meshgrid(np.arange(clip.iw) + .5, np.arange(clip.ih) + .5)
    with (folder / 'in.rgba').open('xb') as out:
        for i in range(clip.frames):
            dx, dy = clip.offset(i)
            chart(x - dx, y - dy).tofile(out)
    np.zeros((clip.frames, clip.ih, clip.iw, 2), '<f2').tofile(folder / 'motion.rg16f')
    np.full((clip.frames, clip.ih, clip.iw), .02, '<f4').tofile(folder / 'depth.r32f')
    np.zeros((clip.frames, clip.ih, clip.iw), 'u1').tofile(folder / 'reactive.r8')
    return clip.inspect(folder)


def main(args):
    clip = Clip(640, 360, 1280, 720, 8, 30, 'rgss')
    root = args.output
    root.mkdir(mode=0o700)
    src = root / 'inputs'
    report = {'build': load_build(args.bin), 'inputs': generate(src, clip), 'providers': {}}
    x, y = np.meshgrid((np.arange(clip.ow) + .5) / 2, (np.arange(clip.oh) + .5) / 2)
    target = chart(x, y)[:, :, :3].astype('f4')
    for name, runtime in (('dlss', args.dlss), ('fsr4', args.fsr4)):
        if not runtime:
            continue
        checks = {'runs': []}
        for i, kind in enumerate(('all', 'all', 'opposite')):
            out = root / f'{name}-{i}'
            data = run_vendor(args.bin, name, runtime, clip, src, out, kind)
            result = np.memmap(out / 'out.rgba', 'u1', mode='r', shape=(8, clip.oh, clip.ow, 4))
            err = np.abs(result[-1, ..., :3] - target)
            data['chart_mae'] = float(err.mean())
            data['patch_mae'] = max(float(err[40:100, 400 * n + 80:400 * n + 350].mean())
                                    for n in range(3))
            checks['runs'].append(data)
        a, b, wrong = checks['runs']
        require(a['rgba_sha256'] == b['rgba_sha256'], name + ' nondeterministic repeat')
        require(a['chart_mae'] * 1.5 < wrong['chart_mae'], name + ' failed sign control')
        require(a['patch_mae'] < 4, name + ' failed color control')
        print(name, a['provider'], 'chart', a['chart_mae'], 'opposite', wrong['chart_mae'],
              'patch', a['patch_mae'])
        report['providers'][name] = checks
    if 'zero' in report['build']['bin_sha256']:
        info = run_zero(args.bin, clip, src, root / 'zero', True)
        require(info['voted'] and info['locked_total'][-1], 'ZeroSR reached no temporal dispatch')
        print('ZeroSR voted', info['voted'], 'locked', info['locked_total'][-1])
        report['zero'] = info
    require(report['providers'], 'no vendor was exercised')
    (root / 'verification.json').write_text(json.dumps(report, indent=2, sort_keys=True) + '\n')


if __name__ == '__main__':
    p = ArgumentParser(description=__doc__)
    p.add_argument('bin', type=Path)
    p.add_argument('output', type=Path)
    p.add_argument('--dlss', type=Path, help='NGX DLSS native shared library')
    p.add_argument('--fsr4', type=Path, help='fsr4-vk INT8 shared library')
    main(p.parse_args())
