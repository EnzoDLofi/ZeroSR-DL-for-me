"""Observe the real accumulator's half-resolution motion on retained RGSS walks."""
import argparse
import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

import numpy as np
from build import HERE, digest
from clips import Clip, load_build, require, run_process, run_zero
from controllers import variant
from scales import settings
from streams import checked, pack


def layout(data, clip):
    """chain_replay.c writes four tile RGBA16F images, half-resolution RG16F flow, box and base."""
    w, h = (clip.iw+1)//2, (clip.ih+1)//2
    tiles = ((w+7)//8)*((h+7)//8)*32
    raw = data.reshape(clip.frames, tiles+12*w*h)
    planes = raw[:, tiles:].reshape(clip.frames, 3, h, w, 4)
    return planes[:, 0].view('<f2'), planes[:, 1]


def restore(source, refs, worker, clip, meta):
    scene = meta['settings']['scene']
    require(meta['settings'] == settings(scene, (clip.iw, clip.ih)), 'wrong assessment clip')
    witness = meta['sources']['rgss'][0]['files']
    source.mkdir(mode=0o700)
    if scene == 'station':
        clip.write(source)
        subprocess.run([worker / 'station', source, 'walk', '7351', 'blink', '0', '0', '256', 'base', '0'],
                       check=True)
        require(clip.inspect(source) == witness, 'station input changed')
    else:
        require(scene == 'turbine', 'wrong scene')
        for name in ('in.rgba', 'ledger.txt'):
            arg = refs / f'{clip.iw}x{clip.ih}' / 'rgss' / name
            with checked(arg, source / ('tmp-' + name), witness[name]) as path:
                shutil.copyfile(path, source / name)
    require(all(digest(source / k) == witness[k] for k in ('in.rgba', 'ledger.txt')), 'different stimulus')


def state(worker, record, entry, name, source, root, folder, clip):
    require(load_build(worker) == record['build'], 'changed worker')
    segment, = record['results']['zero-accum']['segments']
    require(not segment['recenter_option'] and segment['temporal'], 'unsupported control')
    private = root / name
    rows = []

    def execute(path, command):
        rows.extend(run_process(path, [*command, 'state=state']))
        return rows

    actual = run_zero(worker, clip, source, private, True, segment['sharp'], segment['grid'], execute=execute)
    require(actual['rgba_sha256'] == entry['images'][name] and all(actual[k] == segment[k]
            for k in ('provider', 'grid', 'sharp', 'verdict', 'locked_total', 'voted')), 'output drift')
    require(all(len(row.split()) == 8 for row in rows[11:]), 'missing accumulator state')
    flow, box = layout(np.memmap(private / 'state', mode='r', dtype='u1'), clip)
    require(np.isfinite(flow[11:]).all(), 'invalid flow')
    # Never retain slots before valid votes, which can contain untouched readback memory.
    result = {'image': actual['rgba_sha256'], 'worker': record['build']['bin_sha256']['zero']}
    for channel, active in (('flow', flow[11:]), ('box', box[11:])):
        raw = private / channel
        active.tofile(raw)
        sha = digest(raw)
        archive = folder / (name + '.' + channel + '.zst')
        result[channel] = {'sha256': sha, 'packed_sha256': pack(raw, archive, sha)}
    return result


def main(a):
    require(int(os.getenv('THOR_JOBS', '0')) >= 1, 'use host_slots.py')
    receipt = a.bins / 'receipt.json'
    proof = json.loads(receipt.read_text())
    size, scene = a.size, proof['scene']
    entry = proof['sizes'][size]
    names = [k for k, _ in a.controllers]
    workers = dict(a.worker)
    require(len(set(names)) == 2 and set(names) == set(workers) and len(a.worker) == len(names),
            'two named workers required')
    records = {}
    for name, folder in a.controllers:
        path = folder / size / 'report.json'
        require(name in proof['candidates'] and digest(path) == entry['reports'][name],
                'unregistered input report')
        records[name] = json.loads(path.read_text())
    left, right = records.values()
    require(left['settings'] == right['settings'] and left['sources']['rgss'] == right['sources']['rgss'],
            'inconsistent inputs')
    clip = Clip(*left['settings']['input'], 1920, 1080, 24, 30., 'rgss')
    require(size == f'{clip.iw}x{clip.ih}', 'incorrect size')
    a.output.mkdir(mode=0o700)
    info = {'schema': 1, 'scene': scene, 'input': size, 'bins_sha256': digest(receipt),
            'script_sha256': digest(HERE / 'wire_state.py'), 'first': 11, 'arms': {}}
    with tempfile.TemporaryDirectory(dir=a.output) as tmp:
        root = Path(tmp)
        source = root / 'current'
        restore(source, a.references, workers[names[0]], clip, left)
        for name in names:
            with tempfile.TemporaryDirectory(dir=root) as work:
                info['arms'][name] = state(workers[name], records[name], entry, name, source, Path(work),
                                          a.output, clip)
            print('Confirmed output with state readback', name, scene, size, flush=True)
    with (a.output / 'observed.json').open('x') as out:
        json.dump(info, out, indent=2, sort_keys=True)
        out.write('\n')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ('references', 'bins', 'output'):
        parser.add_argument(key, type=Path)
    parser.add_argument('size', help='verified input resolution')
    parser.add_argument('controllers', type=variant, nargs=2, metavar='NAME=PATH')
    parser.add_argument('--worker', type=variant, action='append', default=[], metavar='NAME=PATH')
    main(parser.parse_args())
