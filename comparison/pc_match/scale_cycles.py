"""Capture the moving Cycles camera at three input sizes with one common 16-sample reference."""
import argparse
import json
import math
import os
import shutil
import tempfile
from dataclasses import replace
from pathlib import Path

from build import HERE, digest
from clips import require
from cycles_capture import (
    CASES,
    CENTERS,
    COLOR,
    PATTERNS,
    SCRIPT,
    SOURCES,
    freeze,
    fresh_render,
    validate,
)
from run import check_reference
from scales import SIZES, dimensions

GRID = HERE / 'subpasses.py'


def pack(folder, case, blender, reuse=None):
    folder.mkdir(mode=0o700)
    record = {'schema': 1, 'settings': case.settings(), 'renderer_sha256': digest(SCRIPT),
              'blender_sha256': digest(blender), 'proofs': {}, 'sources': {}}
    record['grid'] = {'sampler': digest(GRID), 'driver': digest(HERE / 'scale_cycles.py')}
    if reuse:
        origin = json.loads((reuse / 'index.json').read_text())
        same = replace(case, source=tuple(origin['settings']['input']))
        validate(origin, same)
        require(all(record[k] == origin[k] for k in ('blender_sha256', 'renderer_sha256')),
                'different engine for shared truth')
        record['grid']['reference_proof'] = origin['grid']['reference_proof']
        record['grid']['reused_index_sha256'] = digest(reuse / 'index.json')
        record['proofs']['native'] = origin['proofs']['native']
        for name in ('native', 'reference'):
            record[name] = origin[name]
            group = folder / name
            group.mkdir()
            keys = COLOR if name == 'native' else (*COLOR, *CENTERS)
            for k in keys:
                archive = k + '.zst'
                os.link(reuse / name / archive, group / archive)
    for pattern in PATTERNS if reuse else (*PATTERNS, 'native'):
        print(folder.name, pattern, flush=True)
        generation = not reuse and pattern == 'rgss'
        native = pattern == 'native'
        with tempfile.TemporaryDirectory(dir=folder) as temp:
            raw = Path(temp)
            # The other jobs are single-sampled inputs or native 2x2 AA.
            # Only the shared 4x4 target needs multiple camera offsets.
            proof = fresh_render(blender, raw, case if generation else replace(case, spp=4),
                                 pattern, generation or native, folder / (pattern + '.log'),
                                 program=GRID if generation else SCRIPT)
            record['proofs'][pattern] = proof
            if not native:
                files = case.clip(pattern).inspect(raw)
                require(set(files) == set(SOURCES), 'incomplete engine sources')
                record['sources'][pattern] = files
                freeze(folder / pattern, raw, SOURCES)
            if generation or native:
                name = 'native' if native else 'reference'
                record[name] = check_reference(raw, math.prod(case.output)*case.frames)
                keys = COLOR if native else (*COLOR, *CENTERS)
                freeze(folder / name, raw, keys)
                if generation:
                    record['grid']['reference_proof'] = proof
    validate(record, case)
    require(digest(blender) == record['blender_sha256'], 'changed engine')
    with (folder / 'index.json').open('x') as out:
        json.dump(record, out, indent=2, sort_keys=True, allow_nan=False)
        out.write('\n')


def capture(root, blender):
    require(int(os.getenv('THOR_JOBS', '0')) >= 1, 'use host_slots.py')
    root.mkdir(mode=0o700)
    origin = None
    for size in SIZES[:3]:
        folder = root / dimensions(size)
        case = replace(CASES['turbine-walk'], source=size, output=(1920, 1080))
        pack(folder, case, blender, origin)
        origin = origin or folder


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('destination', type=Path)
    parser.add_argument('--blender', default='blender')
    args = parser.parse_args()
    path = shutil.which(args.blender)
    require(path is not None, 'Blender unavailable')
    os.umask(0o077)
    capture(args.destination, Path(path))
