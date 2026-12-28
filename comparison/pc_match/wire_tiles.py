"""Retain voted tile search stages from a matched diagnostic replay with no shader edits."""
import argparse
import json
import os
import tempfile
from pathlib import Path

import numpy as np
from build import HERE, digest
from clips import Clip, require
from controllers import variant
from streams import pack
from wire_state import restore, state

STAGES = ('smooth', 'coarse', 'pick', 'fine')


def layout(raw, clip):
    hw, hh = (clip.iw+1)//2, (clip.ih+1)//2
    tw, th = (hw+7)//8, (hh+7)//8
    tiles = tw*th*32
    return raw.reshape(clip.frames, tiles+hw*hh*12)[:, :tiles].view('<f2').reshape(-1, 4, th, tw, 4)


def locked(rows):
    scored = [r.split() for r in rows]
    require(len(scored) == 24 and all(len(scored[t]) == 8 and int(scored[t][0]) == t and
            int(scored[t][1]) == t % 4 and int(scored[t][3]) > 0 and scored[t][5:7] == ['0', '0']
            for t in range(10, 24)), 'requires locked RGSS with zero prior and current rotation')


def main(a):
    require(int(os.getenv('THOR_JOBS', '0')) >= 1, 'use host_slots.py')
    obs_path = a.state / 'observed.json'
    obs = json.loads(obs_path.read_text())
    size, scene = obs['input'], obs['scene']
    location = a.bins / 'receipt.json'
    require(digest(location) == obs['bins_sha256'], 'motion data is for another assessment')
    entry = json.loads(location.read_text())['sizes'][size]
    name, root = a.controller
    report = root / size / 'report.json'
    require(digest(report) == entry['reports'][name], 'different replay')
    record = json.loads(report.read_text())
    clip = Clip(*record['settings']['input'], 1920, 1080, 24, 30., 'rgss')
    info = {'schema': 1, 'scene': scene, 'input': size, 'arm': name, 'worker': obs['arms'][name]['worker'],
            'bins_sha256': digest(location), 'observed_sha256': digest(obs_path),
            'script_sha256': digest(HERE / 'wire_tiles.py'),
            'first': 11, 'stages': STAGES, 'source': {}}
    a.output.mkdir(mode=0o700)
    with tempfile.TemporaryDirectory(dir=a.output) as tmp:
        work = Path(tmp)
        source, scratch = work / 'current', work / 'analysis'
        scratch.mkdir(mode=0o700)
        restore(source, a.references, a.worker, clip, record)
        actual = state(a.worker, record, entry, name, source, scratch, work, clip)
        expected = obs['arms'][name]
        require(actual['worker'] == expected['worker'] and actual['image'] == expected['image'] and
                all(actual[k]['sha256'] == expected[k]['sha256'] for k in ('box', 'flow')), 'motion drift')
        folder = scratch / name
        locked((folder / 'stdout.txt').read_text().splitlines())
        tiles = layout(np.memmap(folder / 'state', mode='r', dtype='u1'), clip)[11:]
        require(np.isfinite(tiles).all(), 'nonfinite tile')
        tiles.tofile(work / 'tiles.bin')
        for key, path in (('tiles.bin', work / 'tiles.bin'), ('in.rgba', source / 'in.rgba'),
                          ('ledger.txt', source / 'ledger.txt')):
            sha = digest(path)
            archive = pack(path, a.output / (key + '.zst'), sha)
            info['source'][key] = {'sha256': sha, 'packed_sha256': archive}
    with (a.output / 'tiles.json').open('x') as out:
        json.dump(info, out, indent=2, sort_keys=True)
        out.write('\n')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ('references', 'bins', 'state', 'worker', 'output'):
        parser.add_argument(key, type=Path)
    parser.add_argument('controller', type=variant, metavar='NAME=PATH')
    main(parser.parse_args())
