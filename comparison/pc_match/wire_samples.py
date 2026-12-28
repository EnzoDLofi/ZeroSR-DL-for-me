"""Check observed 900p foreground taps against true and controller motion at the fixed 1080p center."""
import argparse
import json
import math
import tempfile
from collections import defaultdict
from pathlib import Path

import numpy as np
from build import HERE, digest
from clips import RGSS, Clip, require
from controllers import variant
from summarize import write_table
from wire_state import restore
from wire_support import assessment, nearest, reduce_bins, samples, stages

FIELDS = ('pixels', 'source', 'source_vector', 'prior', 'prior_only', 'neither',
          'chosen_same_tap', 'fine4_same_tap', 'fine16_same_tap', 'fine16_within1', 'chosen_within1')


def sample(scene, t, point, depth, identities):
    """The nearest observed sample to a display point. Require the expected first-hit surface and pixel."""
    q = point * (5/6) + RGSS[t % 4]
    j = np.floor(q).astype('i4')
    x, y = j.T
    yes = (x >= 0) & (x < 1600) & (y >= 0) & (y < 900)
    slot = np.clip(y*1600+x, 0, 1600*900-1)
    # Pixel offset uses the current image scale, before perspective correction.
    d = (j + .5 - q) * 1.2
    z = .05 / np.maximum(depth[t, slot], 1.e-8)
    if scene == 'station':
        # The rail is the only surface at this depth. A source HUD records depth 1.
        yes &= abs(z - (2.7-.032*t)) < .0002
    else:
        tick = t - 11.5
        focal = 540/math.tan(.5)
        world = z + .045*tick
        sx = (x+.5-RGSS[t % 4][0])*1.2
        world_x = -.069*tick + (sx-960)*z/focal
        center = -5.14 + .089*(identities-508)
        yes &= (world >= 5.5138) & (world <= 5.6062) & (abs(world_x-center) <= .01175)
    return yes & (d >= -.5).all(axis=1) & (d < .5).all(axis=1), j, slot


def evaluate(inputs, depth, motion):
    scene, shape, _, _, ids, _, _, _, _ = inputs
    groups = defaultdict(lambda: np.zeros((24, len(FIELDS))))
    for t, i, labels, actual, chosen, bx, by, raw in samples(*inputs):
        centers = np.stack((i % 1920, i // 1920), axis=1) + .5
        now, _, slot = sample(scene, t, centers, depth, ids[t, i])
        source_vector = motion[t, slot].astype('f4')*1.2
        confirmed = now & (((source_vector-actual)**2).sum(axis=1) <= .5**2)
        before, expected, _ = sample(scene, t-1, centers + actual, depth, ids[t, i])
        q = centers * (5/6) + RGSS[(t-1) % 4]
        selected = before & (np.floor(q + chosen*(5/6)) == expected).all(axis=1)
        p = stages(raw, shape)['fine']
        area = np.zeros(len(i), 'i4')
        for oy in (-1, 0, 1, 2):
            for ox in (-1, 0, 1, 2):
                cand = p[np.clip(by+oy, 0, p.shape[0]-1), np.clip(bx+ox, 0, p.shape[1]-1)]
                match = (np.floor(q + cand*(5/6)) == expected).all(axis=1)
                area[match] |= 3 if 0 <= oy <= 1 and 0 <= ox <= 1 else 2
        fine = dict(nearest(p, actual, bx, by))[16][0] <= 1.
        picked = ((actual-chosen)**2).sum(axis=1) <= 1.
        metrics = (None, now, confirmed, before, before & ~now, ~(before | now), selected,
                   before & ((area & 1) != 0), before & (area != 0), fine, picked)
        for label, which in (('all', np.ones(len(i), bool)), ('current', now), ('prior-only', before & ~now),
                             ('no-tap', ~(before | now))):
            for j, v in enumerate(metrics):
                groups[label][:, j] += np.bincount(labels, weights=which if v is None else which & v,
                                                    minlength=24)
    for layer, table in groups.items():
        for tag, values in sorted(reduce_bins(table).items()):
            yield [tag, layer, *map(int, values)]


def main(a):
    with assessment(a) as (info, inputs, view, _):
        require(info['input'] == '1600x900', 'expected 900p')
        path = a.controllers[1][1] / info['input'] / 'report.json'
        record = json.loads(path.read_text())
        with tempfile.TemporaryDirectory(dir=a.output) as td:
            if info['scene'] == 'station':
                source = Path(td) / 'source'
                require(a.worker and digest(a.worker / 'station') == record['build']['bin_sha256']['station'],
                        'supply recorded station renderer')
                restore(source, a.references, a.worker, Clip(1600, 900, 1920, 1080, 24, 30., 'rgss'), record)
            else:
                source = a.references / info['input'] / 'rgss'
            files = record['sources']['rgss'][0]['files']
            depth = view(source / 'depth.r32f', 'depth', files['depth.r32f'], '<f4', (24, 1600*900))
            motion = view(source / 'motion.rg16f', 'motion', files['motion.rg16f'], '<f2', (24, 1600*900, 2))
            rows = list(evaluate(inputs, depth, motion))
    table = a.output / 'samples.csv'
    write_table(table, ('group', 'layer', *FIELDS), rows)
    info.update(samples_sha256=digest(table), driver_sha256=digest(HERE / 'wire_samples.py'))
    with (a.output / 'samples.json').open('x') as out:
        json.dump(info, out, indent=2, sort_keys=True)
        out.write('\n')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ('references', 'bins', 'state', 'tiles', 'output'):
        parser.add_argument(key, type=Path)
    parser.add_argument('--worker', type=Path)
    parser.add_argument('controllers', type=variant, nargs=2, metavar='NAME=PATH')
    main(parser.parse_args())
