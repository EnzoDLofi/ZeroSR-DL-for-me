"""Read the existing Zero accumulator flow probe. This file never supplies renderer inputs to Zero."""
from pathlib import Path
import tempfile

import numpy as np

from engine_split import isolated, run_zero
from instrument import digest, require
from isolated import plain


def decode(path, clip):
    """chain_replay.c writes four tile images, then flow, box and base for each 2×2 input cell."""
    w, h = (clip.iw+1)//2, (clip.ih+1)//2
    before = ((w+7)//8)*((h+7)//8)*32
    step = before+12*w*h
    require(path.stat().st_size == step*clip.frames, 'changed flow layout')
    raw = np.memmap(plain(path), 'u1', mode='r', shape=(clip.frames, step))
    planes = raw[:, before:].reshape(clip.frames, 3, h, w, 4)
    return planes[:, 0].view('<f2'), planes[:, 1]


def replay(source, clip, binary, evidence, stack):
    """A new isolated replay must reproduce every displayed pixel and the lock count."""
    root = Path(stack.enter_context(tempfile.TemporaryDirectory()))
    out = root / 'worker'
    require(digest(plain(binary)) == evidence['binary_sha256'], 'wrong flow probe executable')

    def execute(where, args):
        return isolated(where, [binary, *args[1:], 'state=state'])

    trial = run_zero(binary.parent, clip, source, out, True, execute=execute)
    require(trial['rgba_sha256'] == evidence['rgba_sha256'] and
            trial['locked_total'][-1] == evidence['locked'] and digest(binary) == evidence['binary_sha256'],
            'different image or lock count on readback')
    rows = [r.split() for r in (out / 'stdout.txt').read_text().splitlines()]
    require(all(len(r) == 8 and int(r[3]) > int(rows[t-1][3]) for t, r in enumerate(rows) if t >= 15),
            'flow not current in the final nine frames')
    return Field(out / 'state', clip)


class Field:
    def __init__(self, path, clip):
        self.full_sha256 = digest(path)
        self.flow, self.box = decode(path, clip)
        self.clip = clip
        self.samples = {}
        require(np.isfinite(self.flow[15:]).all(), 'nonfinite flow readback')

    def masks(self, t, index, contrast):
        x, y, _, dx, dy = index
        # jsr_acc_quad.vert and jsr_acc.frag compute
        # cell = ivec2((uv * input - .5) * .5 + .25).
        a = ((x+.5)*self.clip.iw/(2*self.clip.ow)).astype('i')
        b = ((y+.5)*self.clip.ih/(2*self.clip.oh)).astype('i')
        ex, ey = self.flow[t, b, a].astype('f8').T
        epe = np.hypot(dx-ex, dy-ey)
        speed = np.hypot(dx, dy)
        estimate = np.hypot(ex, ey)
        count = self.box[t, b, a, 3]
        moving = (speed > .5) & (contrast > 8)
        self.samples[t] = epe[moving]
        result = {'moving-edge': moving, 'flow-off': moving & (estimate <= .5),
                  'zero-count': moving & (count == 0)}
        for key, lo, hi in [('under-0.25', 0, .25), ('0.25-0.5', .25, .5), ('0.5-1', .5, 1),
                            ('1-2', 1, 2), ('2-4', 2, 4), ('4+', 4, np.inf)]:
            hit = (epe >= lo) & (epe < hi)
            result['flow-error/'+key] = hit
            result['edge-error/'+key] = hit & moving
        return result

    def summary(self):
        require(sorted(self.samples) == list(range(16, 24)), 'incomplete motion windows')
        epe = np.concatenate(list(self.samples.values()))
        return {'state': self.full_sha256, 'source': digest(Path(__file__)),
                'moving_edge_count': len(epe),
                'median': float(np.median(epe)) if len(epe) else None,
                'p90': float(np.percentile(epe, 90)) if len(epe) else None,
                'over_1': int((epe >= 1).sum())}
