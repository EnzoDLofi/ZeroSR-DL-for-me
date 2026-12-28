"""Turn streaming sums into paired quality endpoints. Full rows stay on disk."""
import json
import math
import subprocess
import numpy as np

from clips import require

CLASSES = ('sky', 'opaque', 'foliage', 'wire', 'actor', 'held', 'hud', 'live', 'all')


def quality(row):
    (n, total, rgb2, linear2, severe, y2, err_h, target2, test2, cross,
     bright, bright_err, dark, dark_err, lost, tracked, flicker2) = map(float, row)
    require(n > 0, 'empty quality row')
    # A single high-frequency energy ratio, measured separately for the
    # chosen clip/window/class. Only the raw endpoints describe actual output.
    gain = math.sqrt(target2 / test2) if target2 > 0 and test2 > 0 else None
    result = dict(
        pixels=int(n), mae=total / (3 * n),
        rgb_rmse=math.sqrt(rgb2 / (3 * n)),
        psnr=10 * math.log10(255**2 * 3 * n / rgb2) if rgb2 else None,
        linear_rmse=math.sqrt(linear2 / (3 * n)),
        severe=int(severe), severe_ppm=severe * 1e6 / n, luma_rmse=math.sqrt(y2 / n),
        detail=cross / target2 if target2 else None,
        hf_ratio=math.sqrt(test2 / target2) if target2 else None,
        match_gain=gain, matched_luma_rmse=None, matched_hf_rmse=None,
        bright=int(bright), bright_error=bright_err / bright if bright else None,
        dark=int(dark), dark_error=dark_err / dark if dark else None,
        lost_fraction=lost / (bright + dark) if bright + dark else None,
        tracked=int(tracked), flicker=math.sqrt(flicker2 / tracked) if tracked else None)
    if gain is not None:
        d = gain - 1
        result['matched_luma_rmse'] = math.sqrt(max(0, (y2 + 2*d*err_h + d*d*test2) / n))
        result['matched_hf_rmse'] = math.sqrt(max(0, (target2 - 2*gain*cross + gain*gain*test2) / n))
    return result


def summarize(rows):
    stats = np.asarray([r['stats'] for r in rows], dtype=np.float64).sum(axis=0)
    by_class = {k: quality(s) for k, s in zip(CLASSES, stats) if s[0]}
    worst = max(rows, key=lambda r: r['worst'][0])
    result = by_class.pop('all')
    result['classes'] = by_class
    result['worst32'] = [worst['frame'], *worst['worst']]
    result['trail'] = [
        {'age': i, 'pixels': int(n), 'directed_error': float(err/n) if n else None,
         'old_color_fraction': float(bad/n) if n else None}
        for i, (n, err, bad) in enumerate(np.asarray([r['trail'] for r in rows]).sum(axis=0))]
    return result


def measure(exe, ref, image, clip, warm, destination, cut=-1, reset=-1):
    require(0 <= warm < clip.frames, 'invalid warmup')
    with destination.open('x') as stream:
        subprocess.run([exe, ref, image, str(clip.ow), str(clip.oh), str(clip.frames),
                        str(cut), str(reset)], stdout=stream, check=True)
    rows = [json.loads(line) for line in destination.read_text().splitlines()]
    require([r['frame'] for r in rows] == list(range(clip.frames)), 'incomplete scores')
    require(all(r['stats'][-1][0] == clip.ow * clip.oh for r in rows), 'partial frame')
    return {'whole': summarize(rows), 'settled': summarize(rows[warm:]),
            'per_frame': [quality(r['stats'][-1]) for r in rows]}
