"""Match packed post velocities to independent CPU predictions on the four development paths."""

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from hashlib import sha256
from pathlib import Path

import numpy as np

import flow_control as flow
from build import SR, digest
from clips import require
from rebuild_post import reconstruct

MOTION = SR / "temporal_bench/motion"
sys.path.insert(0, str(MOTION))
import velocity_grid as vg


def instrument(source):
    """Only the replay copy reads the extra images. Keep the seven original planes intact."""
    s = flow.substitute(
        source,
        "uint8_t *believe = host_buffer(at[7],",
        """const int gw = (w+3)/4, gh = (h+3)/4;
    size_t extra = ((size_t)gw*gh+7)*8;
    uint8_t *believe = host_buffer(at[7] + extra,""",
    )
    s = flow.substitute(s, "const VkImage im[7] =", "const VkImage im[9] =")
    last = "g_acc.i.base[g_acc.c.bank].img"
    s = flow.substitute(
        s, last + "};", last + ", g_acc.i.screen[g_acc.c.bank].img, g_acc.i.phase[g_acc.c.bank].img};"
    )
    s = flow.substitute(
        s,
        "k = motion ? 0 : 4; k < 7;",
        "k = motion ? 0 : 4; k < (motion && recorded.post && g_acc.c.post_ready ? 9 : 7);",
    )
    s = flow.substitute(s, "bufferOffset = at[k]", "bufferOffset = k==8 ? at[7]+(size_t)gw*gh*8 : at[k]")
    s = flow.substitute(
        s,
        "imageExtent = {k > 3 ? hw : tw, k > 3 ? hh : th, 1}",
        "imageExtent = {k==8 ? 7 : k==7 ? gw : k>3 ? hw:tw, k==8 ? 1 : k==7 ? gh : k>3 ? hh:th, 1}",
    )
    s = flow.substitute(
        s,
        "if (fstate) fwrite(believe, 1, at[7], fstate);",
        """if (fstate) {
            if (!(motion && recorded.post && g_acc.c.post_ready)) memset(believe + at[7], 0, extra);
            NEED(fwrite(believe,1,at[7]+extra,fstate)==at[7]+extra);
        }""",
    )
    return s


def paired_build(source, cpp, out):
    inputs = flow.sources(source, cpp)
    replay = source / "temporal_bench/chain_replay.c"
    result = {}
    with tempfile.TemporaryDirectory(dir=out) as temp:
        copy = Path(temp) / "probe"
        shutil.copytree(source, copy)
        (copy / "temporal_bench/chain_replay.c").write_text(instrument(replay.read_text()))
        env = dict(os.environ, LIVE_REPLAY="0", REPLAY_DRIVER="0", ZERO_POST_MOTION="1", TMPDIR=temp)
        for root, name in ((source, "control"), (copy, "probe")):
            subprocess.run(
                ["sh", root / "temporal_bench/build_chain.sh", cpp, out / name], env=env, check=True
            )
            result[name] = digest(out / name)
    require(inputs == flow.sources(source, cpp), "source drift")
    return inputs, result


def run(exe, images, dest, clip):
    dest.mkdir()
    args = [
        exe,
        images / "in.rgba",
        images / "ledger.txt",
        "output",
        f"size={clip.iw}x{clip.ih}",
        f"out={clip.ow}x{clip.oh}",
        "temporal=1",
        "grid=any",
        "sharp=0.0",
        "ms=33",
        "post_motion=1",
        "state=state",
    ]
    env = dict(
        os.environ,
        VK_LOADER_DEBUG="layer",
        VK_INSTANCE_LAYERS="VK_LAYER_KHRONOS_validation",
        VK_LAYER_ENABLES="VK_VALIDATION_FEATURE_ENABLE_SYNCHRONIZATION_VALIDATION_EXT",
    )
    result = subprocess.run(args, cwd=dest, text=True, capture_output=True, env=env, check=True)
    log = result.stderr + "\n" + result.stdout
    flow.validate(log, False)
    require((dest / "output").stat().st_size == clip.ow * clip.oh * clip.frames * 4, "missing displays")
    return digest(dest / "output")


def unpack(raw, w, h):
    tw, th = w // 16, h // 16
    count = 32 * tw * th
    end = count + 3 * w * h
    require(
        w % 16 == h % 16 == 0 and raw.shape == (24, end + (w // 4 * h // 4 + 7) * 8),
        "bad extended ledger size",
    )
    tiles = raw[:, :count].view("<f2").reshape(24, 4, th, tw, 4)
    grid = raw[:, end:-56].view("<f2").reshape(24, h // 4, w // 4, 4)
    phase = raw[:, -56:].view("<f2").reshape(24, 7, 4)
    require(np.isfinite(tiles).all(), "nonfinite tile estimate")
    return raw[:, :end], tiles, grid, phase


def sample(tile, pos):
    """Use the normalized texture coordinates from the Vulkan program in FP32."""
    wh = np.array(tile.shape[1::-1], "f")
    # Keep the normalization step. Interpolating at pos/16 can move a
    # discontinuity across a half-pixel gather on the next iteration.
    xy = pos * (1.0 / (16.0 * wh)) * wh - 0.5
    return np.stack([vg.bilinear(layer, xy) for layer in tile.astype("f").transpose(2, 0, 1)], -1)


def features_at(src, tiles, labels, t, p, scale):
    """Independent packing of the sixteen inputs and four bases used at inference."""
    tile = sample(tiles[t, 0], p)
    vel = tile[:, :2]
    init = vel * scale
    last = sample(tiles[t - 1, 0], p + init)[:, :2]
    accel = (vel - last) * scale
    difference = vg.length(accel)
    start = init - (labels[t, 2:] - labels[t - 1, 2:])
    long, err, span, flat = vg.solve(src[t], src[t - 4], p, 4.0 * init, np.arange(-4, 6, 3), 2)
    short, err1, span1, flat1 = vg.solve(src[t], src[t - 1], p, start, np.arange(-3, 4, 3), 1)
    quality = 1.0 - vg.smooth(0.099 * 0.33, 0.099, err)
    trust = 1.0 - 0.5 * vg.smooth(0.1, 0.6, difference)
    four = (long - 4.0 * init) * 0.25
    one = short - start
    base = four * (trust * quality)[:, None]
    a, b, c = (vg.limit(v, 1.0) for v in (accel, four, one))
    x0 = np.column_stack((quality, trust, np.minimum(1.0, 2.0 * span), flat))
    x1 = np.minimum(1.0, np.column_stack((difference, tile[:, 2:], vg.length(four))))
    x2 = np.minimum(1.0, np.column_stack((10.0 * err1, 2.0 * span1, flat1, vg.length(one))))
    x3 = np.column_stack((vg.dot(a, b), vg.dot(a, c), vg.dot(b, c), vg.length(b - c))).clip(-1, 1)
    return np.column_stack((x0, x1, x2, x3)), np.stack((a, b, c, base), 1), base, vg.dot(vel, vel) >= 0.12


def cpu(src, tiles, labels, t, p, scale, approved, params):
    features, vec, old, valid = features_at(src, tiles, labels, t, p, scale)
    valid &= approved
    coeff = np.maximum(features @ params["0.weight"].T + params["0.bias"], 0)
    coeff = coeff @ params["2.weight"].T + params["2.bias"]
    delta = (vec * coeff[:, :, None]).sum(1)
    delta *= (11 / np.sqrt(1.0 + np.sum(delta * delta, axis=1) * 2.25))[:, None]
    delta[~valid] = 0
    old[~valid] = 0
    return delta, old * 1.5, valid


def boundary(src, tiles, labels, t, p, scale, approved, params, actual):
    """Try the opposite rounding choice, keeping both output fields tied to the same evaluation."""
    matched = np.zeros(len(p), bool)
    prior = tiles[t - 1, 0]
    base = tiles[t, 0].astype("f")
    codes = decode(actual[:, 3])
    # Bound the interpolation perturbation to 1/10,000 of an output pixel.
    # The sensitivity check never replaces the measured predictions.
    for size in (4e-6, 2e-5, 1e-4):
        for axis in range(2):
            for direction in (-1, 1):
                trial = base.copy()
                trial[..., axis] += size * direction
                fields = {(t, 0): trial, (t - 1, 0): prior}
                value, offset, _ = cpu(src, fields, labels, t, p, scale, approved, params)
                matched |= (np.max(np.abs(value - codes), axis=1) <= 0.501) & (
                    np.max(np.abs(actual[:, 1:3].astype("f") - offset), axis=1) <= 0.001
                )
                if matched.all():
                    return matched
    return matched


def compare(grid, phase, tiles, src, labels, params):
    """Evaluate every interior grid point on every settled source."""
    frames, h, w = grid.shape[:3]
    require(frames == 24 and src.shape == (frames, 4 * h, 4 * w), "bad quarter-grid size")
    require(np.isfinite(grid).all() and np.isfinite(phase).all(), "nonfinite grid")
    require(not np.any(grid[:10]) and not np.any(phase[:10]), "unexpected early result")
    require(np.array_equal(phase[12:, 6, :2], labels[12:, 2:] - labels[11:-1, 2:]), "wrong phase offsets")
    decode(grid[..., 3])
    scale = np.full(2, 2 / 3, "f")
    # Omit the training border and reserve room for the first tile lookup.
    y, x = np.mgrid[3 : h - 3, 3 : w - 3]
    totals = np.zeros(11, dtype=np.int64)
    peaks = np.zeros(4)
    for t in range(12, frames):
        for first in range(0, len(y), 16):
            ix, iy = x[first : first + 16].ravel(), y[first : first + 16].ravel()
            p = np.stack([ix * 4 + 2, iy * 4 + 2], axis=1).astype("f")
            approved = phase[t, 5, 1] <= 0.5
            delta, offset, valid = cpu(src, tiles, labels, t, p, scale, approved, params)
            actual = grid[t, iy, ix]
            codes = decode(actual[:, 3])
            gap = np.max(np.abs(codes - delta), axis=1)
            miss = np.any(codes != np.rint(delta), axis=1)
            baseline = np.max(np.abs(actual[:, 1:3].astype("f") - offset), axis=1)
            shifted = baseline > 0.001
            candidate = shifted | miss
            ties = np.zeros(len(ix), bool)
            if candidate.any():
                # Very small arithmetic differences can select opposite neighbours
                # exactly where a gather location rounds to an integer.
                pos = p[candidate]
                v = sample(tiles[t, 0], pos)[:, :2] * scale
                step = 4 * v
                second = vg.solve(src[t], src[t - 4], pos, step, np.array([-4, -1, 2, 5]), 1)[0]
                short = v - phase[t, 6, :2].astype("f")
                opts = np.column_stack([step, second, short])
                ties[candidate] = np.min(np.abs(np.mod(opts, 1.0) - 0.5), axis=1) <= 0.0001
            off = miss & ~ties
            retry = (gap > 0.501) | shifted
            matched = (
                boundary(src, tiles, labels, t, p[retry], scale, approved, params, actual[retry])
                if retry.any()
                else np.empty(0, bool)
            )
            stats = [
                len(ix),
                valid.sum(),
                (actual[:, 3] != 0).sum(),
                miss.sum(),
                shifted.sum(),
                (miss & ties).sum(),
                (off & (gap > 0.501)).sum(),
                (shifted & ~ties).sum(),
                (gap > 1.5).sum(),
                retry.sum(),
                (~matched).sum(),
            ]
            totals += np.asarray(stats, dtype=np.int64)
            peaks = np.maximum(
                peaks, [gap.max(), gap[off].max(initial=0), baseline.max(), baseline[~ties].max(initial=0)]
            )
    keys = (
        "sites",
        "active",
        "nonzero",
        "different",
        "offset_different",
        "gather_tie",
        "far_from_tie",
        "offset_unexplained",
        "over_step",
        "boundary_checks",
        "unmatched",
    )
    report = {k: int(v) for k, v in zip(keys, totals, strict=True)}
    report["maxima"] = list(map(float, peaks))
    return report


def decode(value):
    require(
        np.isfinite(value).all() and np.all((value >= 0) & (value <= 1023) & (value == np.rint(value))),
        "bad packed pair",
    )
    bits = value.astype("i")
    result = ((np.stack([bits, bits >> 5], axis=-1) + 16) & 31) - 16
    require((np.abs(result) <= 15).all(), "invalid velocity lane")
    return result


def verify(report):
    require(
        report["sites"] > 0
        and report["active"] >= 0.25 * report["sites"]
        and report["nonzero"] >= 0.20 * report["sites"],
        "inactive velocity trial",
    )
    require(report["different"] <= report["sites"] * 0.00005, "too many packed differences")
    require(report["offset_different"] <= report["sites"] * 0.00005, "too many gather shifts")
    require(
        not (report["far_from_tie"] or report["offset_unexplained"] or report["unmatched"])
        and report["over_step"] == 0,
        "unexplained velocity discrepancy",
    )


def execute(args):
    out = args.output.resolve()
    out.mkdir(mode=0o700)
    index = json.loads(args.index.read_bytes())
    source = out / "source"
    audit = reconstruct(index, args.tools, source, True)
    reference = json.loads((MOTION / "velocity-fit.json").read_text())
    require(digest(Path(vg.__file__)) == reference["programs"]["grid"], "changed CPU estimator")
    require(digest(args.weights) == reference["params"], "unexpected coefficients")
    with np.load(args.weights, allow_pickle=False) as params:
        model = {k: params[k] for k in params.files}
    inputs, workers = paired_build(source, args.cpp.resolve(strict=True), out)
    report = {
        "build": audit,
        "workers": workers,
        "inputs": inputs,
        "fit": reference["params"],
        "grid": reference["programs"]["grid"],
        "analysis": digest(Path(__file__)),
        "scenes": {},
    }
    for scene in flow.SCENES:
        with tempfile.TemporaryDirectory(dir=out) as scratch:
            tmp = Path(scratch)
            clip, images, _, streams = flow.expand(args.archive.resolve(), scene, tmp)
            display = run(out / "control", images, tmp / "base", clip)
            require(
                display == run(out / "probe", images, tmp / "probe", clip), "observing changed the image"
            )
            state = digest(tmp / "base/state")
            raw = np.memmap(tmp / "probe/state", "u1", "r").reshape(24, -1)
            plain, tiles, grid, phase = unpack(raw, clip.iw, clip.ih)
            require(sha256(plain.tobytes()).hexdigest() == state, "observing changed the ledger")
            src = np.memmap(images / "in.rgba", "u1", "r").reshape(24, clip.ih, clip.iw, 4)[..., 1]
            labels = np.loadtxt(images / "ledger.txt").astype("f")
            result = compare(grid, phase, tiles, src, labels, model)
            print(scene, result, flush=True)
            verify(result)
            report["scenes"][scene] = {
                "streams": {k: streams[k] for k in ("in.rgba", "ledger.txt")},
                "state": state,
                "display": display,
                "fields": sha256(grid.tobytes()).hexdigest(),
                "result": result,
            }
    require(
        inputs == flow.sources(source, args.cpp.resolve(strict=True))
        and all(digest(out / k) == v for k, v in workers.items())
        and report["analysis"] == digest(Path(__file__))
        and report["grid"] == digest(Path(vg.__file__))
        and report["fit"] == digest(args.weights),
        "changed run inputs",
    )
    receipt = out / "velocity.json"
    receipt.write_text(json.dumps(report, indent=2, sort_keys=True, allow_nan=False) + "\n")
    print(digest(receipt))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("index", "tools", "archive", "cpp", "weights", "output"):
        parser.add_argument(name, type=Path)
    execute(parser.parse_args())
