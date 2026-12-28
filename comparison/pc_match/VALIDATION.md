# PC replay synchronization

The Linux NGX Super Resolution library can clear the output image
before writing it from a shader. The replay adapter's transition to
GENERAL used to allow only shader reads and writes. It now also permits
transfer writes. The normal runner rejects Vulkan errors reported on
either standard stream, including errors followed by a zero exit code.

## Commands

Use the [local build setup](README.md) with a recent Khronos validation
layer visible to the loader. This diagnostic requires the Linux Vulkan
loader's device stack trace and a layer supporting VK_LAYER_VALIDATE_SYNC.
It enables both in its process only. Supply an optional earlier build
directory via `--before` for the paired test. Use private directories.

```sh
V=comparison/pc_match
env THOR_JOBS=1 python3 -B "$V/validation.py" \
    "$BIN" "$WORK/sync" --dlss "$DLSS" --fsr4 "$FSR" --before "$BEFORE"
env THOR_JOBS=1 python3 -B "$V/probe.py" \
    "$BIN" "$WORK/chart" --dlss "$DLSS" --fsr4 "$FSR"
```

The first command writes validation logs and a summary and returns
failure if **any** current worker reports a hazard. The second runs a
separate color and jitter check. Each uses generated images throughout.
Validation runs discard their output and supply no timing or quality data.

## Observations on 27 December 2026

Khronos validation 1.4.370, driver 620.85.02, GeForce RTX 3080 Laptop.
Each adapter received four frames from a fresh process per geometry.
Numbers count write-after-write errors for a clear after a layout change.

| Input to output | NGX setting | Previous | Fixed | INT8 previous and fixed |
|---|---|---:|---:|---:|
| 1280×720 to 1920×1080 | Quality | 4 | 0 | 0 |
| 1201×675 to 1920×1080 | Quality | 4 | 0 | 0 |
| 1600×900 to 1920×1080 | Quality | 4 | 0 | 0 |
| 768×432 to 1152×648 | Quality | 4 | 0 | 0 |
| 1920×1080 to 1920×1080 | DLAA | 4 | 0 | 0 |
| 960×540 to 1920×1080 | Performance | 2 | 2 | 0 |
| 640×360 to 1280×720 | Performance | 2 | 2 | 0 |

The first five rows account for all 20 errors involving the adapter's
layout barrier. In the two Performance rows, both reported transitions
are inside `nv.ngx.dlss.Evaluate` on first use. Those four errors remain
in the [validation result](evidence/adapters/validation.json). In
particular, the twofold Performance controls cannot be described as
validation-clean. We have no evidence that the warnings explain a
visible artifact. The private NGX implementation and driver behavior
remain outside this harness.

The independent chart runs, including the opposite-sign controls,
reproduced the earlier RGBA bytes. On the private pilot the two repeats
of each corrected adapter matched the archived control. See the [build
and probe checks](evidence/adapters/checks.json). Every prior table
identifies the actual worker used for that capture. A clean result on
a later worker does not retrospectively validate an earlier capture.

## Did the archived results move?

The [45 DLSS RGSS repeats](evidence/adapters/replays.csv) cover 1,088
frames across the station, world, turbine and size studies. Each repeat
used the original settings and library, rechecked the camera inputs by
hash and ran the corrected adapter. Forty-one output streams matched
exactly. The other four were repeated twice each with the current and
historical executables in alternating order. The archived study binary
also predates later camera support and differs from the immediately
preceding build used for the synchronization comparison above.

| Case | Four repeats matching first corrected result | Largest absolute late PSNR shift, dB | Largest absolute late flicker shift |
|---|---:|---:|---:|
| Station brake | 4 | 0.000190 | 0.000087 |
| Odd town pan | 4 | 0.000070 | 0.000041 |
| Turbine 1280×720 | 4 | 0.000185 | 0.000160 |
| Turbine 960×540 | 3 | 0.000788 | 0.000476 |

The [repeat table](evidence/adapters/variations.csv) gives signed
changes against the archived scores for frames 12–23. Each scene
keeps its original reference, with 256 samples for station and 16 for
town and turbine.
For the two turbine cases we also compared all 24 decoded frames to
the original packed images. At 720p the largest per-channel difference
was 42 codes. At 540p one archived-worker rerun changed RGB at 2,590,357
of 49,766,400 pixels, reaching 146 codes and 53 pixels at or above 64
codes. The other three reached 120 codes and 44 such pixels. This is
the twofold NGX Performance case with the outstanding first-use errors.
Small score changes do not bound the largest local difference. These
observations cannot establish the cause of drift. With only hashes and
scores retained for the other two originals, their pixel columns use
the first repeat as comparator. Their original pixel deltas are unknown.

To recheck with the local development archive and a compatible station
build, use the same Vulkan driver selection as the original comparison.
The optional repeatable `--case` argument accepts the first column of
the replay table. This program only enumerates the five named public
study manifests.

```sh
env THOR_JOBS=1 python3 -B "$V/adapter_replay.py" \
    "$ARCHIVE_ROOT" "$BIN" "$DLSS" "$WORK/observations"
```
