"""Audit isolated Android post replays. No access to the device, foreground apps or held-out data."""

import argparse
import itertools
import json
import math
import re
import statistics
import sys
import tempfile
from pathlib import Path

import numpy as np

from build import HERE, SR, digest
from clips import Clip, require
from measure import measure

sys.path.insert(0, str(SR / "temporal_bench"))

import readback

GROUPS = {"turnip-720", "turnip-540", "system-720", "system-540"}
RECEIPT = "d8df39ab4404aa6c964a875f2e54a3f59446d946b16014116415f9b8f784fe01"
# Each new process has one explicit mode. The timing runs reuse a
# private application cache only within one size, driver and binary.
SEQUENCES = {
    "picture": (("rw", 0, 0), ("ac", 0, 0), ("ac", 1, 0), ("rw", 1, 0)),
    "paced": (
        ("rw", 1, 60),
        ("ac", 1, 60),
        ("ac", 1, 60),
        ("rw", 1, 60),
        ("rw", 1, 40),
        ("ac", 1, 40),
        ("ac", 1, 30),
        ("rw", 1, 30),
    ),
    "more": (
        ("ac", 0, 60),
        ("rw", 0, 60),
        ("rw", 1, 60),
        ("ac", 1, 60),
        ("ac", 1, 60),
        ("rw", 1, 60),
        ("rw", 0, 60),
        ("ac", 0, 60),
    ),
}
PIXELS = 1920 * 1080
INPUTS = {
    "540": "6b134f4a7ef1b3769702ee85cf1e167f080815df75045a043a128a3d3cb17a1b",
    "720": "f134ff30b7c9508f8bdd0e5bac38f970791689614ac51fe48caaf48fde4c4fa3",
}
LABELS = "e41813cce1bb57350ac8d8225be6ffc76a9121fc8145b55e30c91d2402405503"


def read(f):
    return json.loads(f.read_bytes())


def pinned(f, value):
    require(digest(f) == value, "changed " + f.name)
    return f


def summary(data):
    return [min(data), statistics.median(data), sorted(data)[(95 * len(data) - 1) // 100], max(data)]


def expected(mode):
    return {
        f"{g}-{i}-{app}-{post}-{fps}": (*g.split("-"), i, app, post, fps)
        for g in GROUPS
        for i, (app, post, fps) in enumerate(SEQUENCES[mode])
    }


def rows(mode, records):
    table = expected(mode)
    require(
        len(records) == len(table) and {r["case"] for r in records} == set(table),
        "missing or repeated test",
    )
    order = {g: 0 for g in GROUPS}
    caches = {}
    for r in records:
        driver, size, i, app, post, fps = table[r["case"]]
        g = driver + "-" + size
        require(
            (driver, size, app, post, fps)
            == tuple(r[k] for k in ("driver", "size", "shader", "post", "fps")),
            "case mismatch",
        )
        require(i == order[g], "case order")
        order[g] += 1
        key = g, app, post
        require(
            r["first"] == (key not in caches) and r["cache_before"] == caches.get(key), "broken cache chain"
        )
        end = r["cache_after"]
        if fps:
            require(
                isinstance(end, list)
                and len(end) == 2
                and 24 < end[0] <= 4194328
                and re.fullmatch("[a-f0-9]{64}", end[1]),
                "cache missing",
            )
        else:
            require(end is None, "cache set in image run")
        caches[key] = end
        pre = r["pre"]
        require(
            pre["confirmed_now"] and pre["npu_running"] and not pre["game"] and pre["idle_ms"] >= 300000,
            "missing isolation",
        )


def timing(r, trace, log):
    count = 192
    start = 72
    rate = readback.delivery([0, 1, 2, 3], trace, log, temporal=True, npu=False, count=count, warmup=start)
    require(
        rate == r["rate"] and rate["matched"] == count - start and not rate["misses"], "delivery mismatch"
    )
    gpu = [float(v.split()[4]) for v in trace.splitlines()]
    ready = readback.records(log, "input", 2, count)
    done = readback.records(log, "complete", 2, count)
    busy = [e[1] - s[1] for s, e in zip(ready, done, strict=True)]
    require(
        all((b[1] - a[1]) * r["fps"] >= 1000000 - r["fps"] for a, b in itertools.pairwise(ready)),
        "incorrect source rate",
    )
    spikes = sum(x * r["fps"] > 1000000 for x in busy[start:])
    require(
        r["gpu"] == summary(gpu[start:])
        and r["busy"] == summary(busy[start:])
        and r["first_us"] == busy[0]
        and r["overs"] == spikes,
        "inconsistent timing",
    )
    return {k: r[k] for k in ("gpu", "busy", "overs", "first_us", "rate")}


def observe(mode, r, src):
    folder = src / r["case"]
    trace = pinned(folder / "out", r["trace"]).read_text()
    log = pinned(folder / "log", r["log"]).read_text()
    driver = "18" if r["driver"] == "turnip" else "8"
    require(re.findall(r"^driver (\d+) ", log, re.MULTILINE) == [driver], "driver mismatch")
    require(r["count"] == (24 if mode == "picture" else 192), "source count")
    values = re.findall(r"^post_motion_sources=(\d+)$", log, re.MULTILINE)
    require(log.splitlines().count("post_motion=1") == r["post"] and len(values) == r["post"], "wrong mode")
    n = int(values[0]) if values else 0
    require(
        n == r["post_sources"]
        and 0 <= n <= r["count"]
        and (not r["post"] or (n == 14 if not r["fps"] else n >= 120)),
        "unexpected motion delivery",
    )
    data = {"name": r["case"], "inputs": r["count"], "enhanced": n, "fresh": r["first"]}
    if r["fps"]:
        data.update(timing(r, trace, log))
    else:
        require(
            r["readback"]
            == readback.check([0, 1, 2, 3] * 6, trace, log, temporal=True, npu=False, first=13),
            "capture log mismatch",
        )
        audit = readback.check([0, 1, 2, 3] * 6, trace, log, temporal=True, npu=False, first=12)
        require((audit["verified"], audit["scored"]) == (13, 12), "missing predecessor")
        require(re.fullmatch("[0-9a-f]{64}", r["picture"]), "invalid image digest")
        data["image"] = r["picture"]
        if r["post"] or r["shader"] == "rw":
            tail = pinned(folder / "tail.rgba", r["tail"])
            require(tail.stat().st_size == 13 * PIXELS * 4, "incorrect readback length")
            data["tail"] = r["tail"]
    return data


def replay(folder, mode, key):
    events = pinned(folder / "events.jsonl", key)
    source = [json.loads(line) for line in events.read_text().splitlines()]
    rows(mode, source)
    items = [observe(mode, r, folder) for r in source]
    require(
        len({tuple(r["pre"][k] for k in ("boot", "crash", "faults")) for r in source}) == 1, "health change"
    )
    by = {r["name"]: r for r in items}
    if mode == "picture":
        for group in GROUPS:
            options = [by[k]["image"] for k in expected(mode) if k.startswith(group + "-")]
            require(
                options[0] == options[1] and len(set(options)) == 3, "disabled path changed or inactive"
            )
    manifest = folder / "SHA256SUMS"
    names = manifest.read_text().splitlines()
    ids = {name: sha for sha, name in (line.split() for line in names)}
    require(
        len(names) == len(ids) and all(re.fullmatch("[a-f0-9]{64}", v) for v in ids.values()),
        "ambiguous payload",
    )
    require(
        ids["labels.txt"] == LABELS and all(ids[k + ".rgba"] == v for k, v in INPUTS.items()),
        "staged inputs",
    )
    info = read(pinned(folder / "receipt.json", RECEIPT))
    require(set(info) == {"rw", "ac"} and ids["rw"] != ids["ac"], "unexpected workers")
    for worker in info:
        require(
            info[worker]["public"] != ids[worker]
            and info[worker]["live"] == info["rw"]["live"]
            and info[worker]["driver"] == info["rw"]["driver"],
            "unexpected worker configuration",
        )
        info[worker]["android"] = ids[worker]
    return {"events": key, "packet": digest(manifest), "build": info, "items": items}


def rgb(tail, truth):
    count = 12 * PIXELS
    y = np.memmap(truth, "u1", "r", shape=(24, PIXELS, 4))
    x = np.memmap(tail, "u1", "r", shape=(13, PIXELS, 4))
    total = bad = 0
    for a, b in zip(x[1:], y[12:], strict=True):
        delta = np.abs(a[:, :3].astype("i") - b[:, :3])
        total += int(np.sum(delta * delta, dtype=np.int64))
        bad += int((delta.max(1) >= 64).sum())
    require(total > 0, "unexpected exact truth")
    return {
        "pixels": count,
        "rgb2": total,
        "psnr": 10.0 * math.log10(3 * count * 255 * 255 / total),
        "severe": bad,
        "severe_ppm": bad * 1e6 / count,
    }


def references(folder, size):
    labels = "labels.txt" if size == "540" else "ledger.txt"
    pinned(folder / labels, LABELS)
    pinned(folder / "in.rgba", INPUTS[size])
    names = ["flow.bin", "truth.rgba", "id.bin", "instance.u32"]
    names.append("coverage.r8" if size == "540" else "truth.rgb16f")
    r = {k: digest(folder / k) for k in names}
    r["in.rgba"] = INPUTS[size]
    r[labels] = LABELS
    if size == "720":
        ref = read(HERE / "evidence/motion-intervention.json")
        require(r == ref["scenes"]["station-pan"]["streams"], "station reference changed")
    return r


def score(r, picture, folder, scorer):
    path = picture / r["name"]
    tail = pinned(path / "tail.rgba", r["tail"])
    result = rgb(tail, folder / "truth.rgba")
    if r["name"].split("-")[1] == "540":
        capture = readback.score(
            folder,
            tail,
            (path / "out").read_text(),
            (path / "log").read_text(),
            scorer,
            temporal=True,
            npu=False,
            tail=True,
            first=12,
        )
        require(capture["sha256"] == r["tail"], "wrong readback range")
        result.update(support=capture["scores"])
    else:
        with tempfile.TemporaryDirectory() as temp:
            scratch = Path(temp)
            out = scratch / "display"
            with out.open("xb") as f:
                f.seek(11 * 4 * PIXELS)
                f.write(tail.read_bytes())
            # Only frame 11 and the twelve scored frames are available.
            # Do not report recursive trail metrics from this readback.
            data = measure(
                scorer,
                folder,
                out,
                Clip(1280, 720, 1920, 1080, 24, 30, "rgss"),
                12,
                scratch / "values.jsonl",
            )["settled"]
            data.pop("trail")
        require(
            abs(data["psnr"] - result["psnr"]) < 0.00001
            and abs(data["severe_ppm"] - result["severe_ppm"]) < 0.005,
            "mismatched RGB score",
        )
        result["station"] = data
    return result


def analyze(args):
    result = {"analysis": digest(Path(__file__)), "readback": digest(Path(readback.__file__)), "inputs": {}}
    for kind in SEQUENCES:
        folder, key = getattr(args, kind)
        data = replay(Path(folder), kind, key)
        require(data["packet"] == args.packet, "packet mismatch")
        if kind != "picture":
            require(data["build"] == result["picture"]["build"], "changed Android sources")
        result[kind] = data
    for size, folder, exe in (("720", args.station, args.metrics), ("540", args.forest, args.scorer)):
        if size == "720":
            pinned(exe, read(HERE / "evidence/motion-intervention.json")["executables"]["metrics"])
        result["inputs"][size] = {"streams": references(folder, size), "score": digest(exe)}
        for r in result["picture"]["items"]:
            if r["name"].split("-")[1] == size and "tail" in r:
                r["scores"] = score(r, Path(args.picture[0]), folder, exe)
                print(r["name"], r["scores"]["psnr"], r["scores"]["severe_ppm"], flush=True)
        require(
            result["inputs"][size]["streams"] == references(folder, size),
            "changed reference during analysis",
        )
    verify(result)
    with args.output.open("x") as f:
        f.write(json.dumps(result, sort_keys=True, allow_nan=False, indent=2) + "\n")
    print(digest(args.output))


def verify(result):
    """Structural checks also available without the original Android captures."""
    require(set(result) == {"analysis", "readback", "inputs", *SEQUENCES}, "unknown evidence")
    require(set(result["inputs"]) == set(INPUTS), "missing reference")
    for size, value in INPUTS.items():
        streams = result["inputs"][size]["streams"]
        labels = "labels.txt" if size == "540" else "ledger.txt"
        require(streams["in.rgba"] == value and streams[labels] == LABELS, "input identity")
    require(len({result[k]["events"] for k in SEQUENCES}) == len(SEQUENCES), "events reused")
    for mode in SEQUENCES:
        report = result[mode]
        require(
            report["packet"] == result["picture"]["packet"]
            and report["build"] == result["picture"]["build"],
            "build changed",
        )
        case = expected(mode)
        require(
            len(report["items"]) == len(case) and {row["name"] for row in report["items"]} == set(case),
            "wrong measurements",
        )
        images = {}
        seen = set()
        order = {}
        for row in report["items"]:
            driver, size, i, app, post, fps = case[row["name"]]
            require(i == order.get((driver, size), 0), "sequence changed")
            order[driver, size] = i + 1
            token = driver, size, app, post
            require(row["fresh"] == (token not in seen), "wrong cache state")
            seen.add(token)
            n = 192 if fps else 24
            require(
                row["inputs"] == n
                and (row["enhanced"] == (n - 10 - int(bool(fps) and row["fresh"])) * post),
                "insufficient post work",
            )
            if fps:
                for key in ("busy", "gpu"):
                    x = row[key]
                    require(len(x) == 4 and x[0] > 0 and sorted(x) == x, "timing order")
                rate = row["rate"]
                require(
                    rate["matched"] == rate["verified"] == 120
                    and not rate["misses"]
                    and rate["offset"] == 0
                    and rate["htp_us"] is None
                    and row["first_us"] > 0
                    and rate["interval_us"] * fps >= 1000000 - fps
                    and rate["gpu_us"] == row["gpu"][1]
                    and rate["fence_us"] == row["busy"][1],
                    "unsupported timing",
                )
                require(
                    0 <= row["overs"] <= 120
                    and (row["overs"] > 0) == (row["busy"][-1] * fps > 1000000)
                    and (row["overs"] == 120) == (row["busy"][0] * fps > 1000000),
                    "bad deadline count",
                )
                continue
            key = driver, size
            images.setdefault(key, []).append(row["image"])
            require(("tail" in row) == ("scores" in row) == bool(post or app == "rw"), "missing readback")
            if "scores" in row:
                m = row["scores"]
                require(
                    m["pixels"] == 12 * PIXELS
                    and 0 < m["rgb2"] <= 3 * 255 * 255 * m["pixels"]
                    and math.isclose(
                        m["psnr"], 10 * math.log10(3 * m["pixels"] * 255 * 255 / m["rgb2"]), abs_tol=1e-10
                    )
                    and 0 <= m["severe"] <= m["pixels"]
                    and m["severe_ppm"] == m["severe"] * 1e6 / m["pixels"],
                    "incorrect RGB score",
                )
                if size == "540":
                    require(m["support"]["all"]["share"] == m["pixels"], "missing visibility")
                else:
                    require(
                        abs(m["station"]["psnr"] - m["psnr"]) < 0.00001
                        and abs(m["station"]["severe_ppm"] - m["severe_ppm"]) < 0.005,
                        "missing station scores",
                    )
        for image in images.values():
            require(image[0] == image[1] and len(set(image)) == 3, "off or inactive")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for mode in SEQUENCES:
        parser.add_argument("--" + mode, nargs=2, metavar=("FOLDER", "EVENTS_SHA256"), required=True)
    parser.add_argument("--packet", required=True, help="SHA-256 of staged SHA256SUMS")
    for key in ("station", "forest", "scorer", "metrics", "output"):
        parser.add_argument("--" + key, type=Path, required=True)
    analyze(parser.parse_args())


if __name__ == "__main__":
    main()
