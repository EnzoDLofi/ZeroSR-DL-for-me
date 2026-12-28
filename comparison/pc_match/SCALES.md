# The same moving camera at four input sizes

This is a stress test of render ratio on a single 24-frame [station walk](STATION.md).
Each run recreates the scene, moving foreground and blinking in-frame HUD
in OpenGL on the laptop, then evaluates independent Vulkan paths on the
same source. The output is always 1920×1080. The 256-sample truth, flow,
IDs, coverage, linear half-float witness and separately rendered four-sample
native AA control matched across all four invocations, byte for byte.

The inputs have zero additional mip bias, 30 Hz frame labels and a reset
at frame 0. A four-phase rotated grid is the main comparison. Zero sees
the composited RGB image and labels. The two engine integrations get
that image plus true motion, reversed depth and reactive masks. The
[driver and signals](PROTOCOL.md) are common across sizes. The results
include no external sharpening. Additional independent passes cover
centered inputs and the providers' Halton controls. The Halton sequence
length changes with the ratio. The five other station trajectories have
only been qualified at [720p](STATION_RESULTS.md).

### Controls and execution

* Zero uses the original 160ba1a0 host chain with no experimental
  recentering. Each RGSS pass reports 17 locked frames out of 24.
  The centered spatial control at 1:1 exactly reproduces the source
  bytes. The temporal 1:1 arm is a diagnostic of the chain, outside
  any assertion about deployment at native size.
* Native Linux NGX supplied Performance (540p), Quality (720p and
  900p) and DLAA (1080p). The 900p input is deliberately above
  the recommended 1280×720 Quality dimensions but inside the runtime's
  reported range. The library identity, requested area and reported
  mode are recorded. NGX's internal model selection is opaque.
* FSR 4.1.1 INT8 used the [verified compatibility runtime](README.md)
  on the same NVIDIA GPU. All traces used the exact profile and 12
  passes per sampled dispatch. The adapter logged Performance, Quality,
  Native and Native respectively. Measured render sizes still differ.
  This is separate from stock Radeon FSR 4.
* The repeated 720p source and target bytes match the earlier campaign
  exactly. Nine of the ten outputs match. FSR INT8 Halton gained
  0.0106 dB on this repeat, consistent with the prior
  [variation](STATION_RESULTS.md). Treat small differences cautiously.

### Settled quality, frames 12–23

Each entry gives RGB PSNR in dB and temporal error in luma codes.
Higher PSNR and lower temporal error are better. The independent native
four-sample AA baseline was 36.14 dB and 4.69 codes throughout.

| Source | Centered Zero | RGSS Zero | RGSS NGX | RGSS INT8 |
|---|---:|---:|---:|---:|
| 960×540 | 26.48 / 12.99 | 26.54 / 12.50 | 30.49 / 4.98 | 29.01 / 6.84 |
| 1280×720 | 28.31 / 10.84 | 28.43 / 10.13 | 30.35 / 5.39 | 31.25 / 5.09 |
| 1600×900 | 29.72 / 9.33 | 29.62 / 9.31 | 31.31 / 4.99 | 32.08 / 4.70 |
| 1920×1080 | 29.15 / 9.12 | 30.37 / 8.47 | 31.88 / 4.72 | 32.52 / 4.44 |

Jitter gives limited leverage here. At 900p it loses 0.09 dB relative
to centered Zero. At 540p it gains 0.07 dB but severe errors increase
from 13,912 to 14,583 ppm. Even at 1:1, temporal Zero trails both
full-signal integrations on this walk. At 900p high-frequency response
is stronger than the vendor arms but residual temporal error is about
twice as high. Check motion stability alongside edge retention.

The [score table](evidence/scales/quality.csv) includes startup-independent
contrast, trail and patch checks. The [phase table](evidence/scales/cycles.csv)
tracks 1,309,172 complete surface trajectories through the final 12
frames. At 540p the four-phase error RMS for Zero, NGX and INT8 is
4.15, 1.38 and 2.05 codes. At 900p it is 3.00, 1.25 and 1.29. The
centered controls also have periodic energy. Motion and scene content
can generate this frequency without jitter.

### Repeats and dispatch time

The [balanced trial data](evidence/scales/dispatch.csv) pools the
final 12 frames from each of three fresh-process repeats. All arms
occupied each position in the order once per size. Figures below are
median / 95th percentile dispatch milliseconds, **under heavy competing
load**. They cannot predict isolated GPU speed or end-to-end latency.

| Source | Zero | NGX | INT8 |
|---|---:|---:|---:|
| 960×540 | 4.66 / 7.81 | 7.94 / 11.35 | 11.61 / 18.19 |
| 1280×720 | 5.23 / 10.05 | 5.91 / 10.21 | 13.65 / 21.66 |
| 1600×900 | 7.67 / 10.45 | 6.66 / 10.08 | 9.72 / 14.73 |
| 1920×1080 | 5.58 / 7.58 | 5.76 / 8.53 | 8.74 / 11.50 |

All 72 endpoint samples showed graphics and compute clients. NVIDIA
reported 97–100% utilization and 1935 MHz. Over 110.89 seconds of
combined replay and validation intervals, the entire GPU consumed
11,065 J (99.8 W) and the CPU package 7,330 J (66.1 W). The
[meter boundaries](METER.md) include other workloads. Do not attribute
those readings to a method, a frame or the handheld.

All 12 Zero outputs reproduced exactly. One 540p NGX repeat differed
in 14,882 of 49,766,400 pixels, maximum 9 codes and RGB mean absolute
difference 0.00016. Six INT8 repeats differed, including all three
native-resolution trials. The largest mean RGB difference was 0.293
codes and maximum single-channel difference 136 codes across these
INT8 repeats. The largest count with a change of at least 64 was
123 pixels. The [trace audit](evidence/scales/traces.json)
checks all 36 workers against the original configurations, frame
labels, resets, dispatch times and Zero decisions. At each size all
281 lines of the INT8 trace matched the original after removing log
timestamps and numbering the 49 object handles by first occurrence.
This preserves aliases and compares the sampled model, constants,
resource bindings and passes. The logs sample three dispatches.
The direct cause is unknown. The main tables keep the
original captures in every case, including the noisier sizes.
The [numeric receipt](evidence/scales/provenance.json) binds the
statistical tables, report identities, control deviations, every
input, shader evidence, driver and energy endpoints.

### Repeat

From the [local build setup](README.md), use a fresh private output,
a verified phase build and a fixed device environment. Check the GPU
selected for both EGL and Vulkan. Keep the shared workstation slot and
set private cache directories as appropriate. The earlier 720p report
is optional. Include it to verify identities and quantify any variation
when the control has the identical worker build.

```sh
V=comparison/pc_match
mkdir -m 700 "$ROOT"
for dim in 960x540 1600x900 1280x720 1920x1080; do
    env THOR_JOBS=1 python3 -B "$V/run.py" "$BIN" "$ROOT/$dim" \
        --scene station --camera walk --seed 7351 --hud blink --effect base --bias 0 --spp 256 \
        --input "$dim" --display 1920x1080 --frames 24 --warm 12 --fps 30 \
        --dlss "$DLSS" --fsr4 "$FSR" --phase-bin "$PHASE" --phase-matched \
        --retain zero-accum dlss-rgss fsr4-rgss --pack zero-center || exit 1
done
for dim in 1600x900 960x540 1920x1080 1280x720; do
    env THOR_JOBS=1 python3 -B "$V/repeat.py" \
        "$BIN" "$ROOT/$dim" "$ROOT/meter-$dim" --dlss "$DLSS" --fsr4 "$FSR" \
        --repeats 3 --energy-index 0 || exit 1
done
python3 -B "$V/scales.py" "$ROOT" "$ROOT/summary" --energy --previous "$CONTROL/report.json"
python3 -B "$V/repeat_trace.py" "$ROOT" "$ROOT/summary/provenance.json" "$ROOT/summary/traces.json"
```

Omit the second loop, `--energy` and the trace audit for quality alone. The verifier
recomputes settled quality from every per-frame log, checks image and
timing identities across paired runs, and checks the exact labels from
the first three traced INT8 dispatches. Local per-frame data and source
hashes support additional paired candidates through `run.py --previous`.

## Independent full-HD Cycles walk

This check repeats the input ratios on the 556-object
[Cycles engine scene](CYCLES.md#bounded-full-hd-walk). It has dynamic
depth, real engine vectors, a rotating impeller and a translating
carriage. No HUD is present. The camera and geometry differ from
station. All sources are single samples with fixed exposure and mip
policy. The common target is a linear 16-sample reference. The
independent four-sample native baseline scored 35.04 dB / 5.18 codes.

| Source | Centered Zero | RGSS Zero | RGSS NGX | RGSS INT8 |
|---|---:|---:|---:|---:|
| 960×540 | 27.18 / 11.35 | 27.35 / 11.11 | 31.40 / 5.12 | 30.57 / 5.75 |
| 1280×720 | 28.94 / 9.57 | 28.98 / 9.46 | 30.88 / 5.34 | 31.60 / 5.18 |
| 1600×900 | 30.18 / 8.63 | 30.21 / 8.14 | 31.68 / 5.07 | 32.33 / 4.88 |

The [full results](evidence/fullhd/quality.csv) show Zero closer to
the target's high-frequency energy at 900p (0.948 vs 0.801 and
0.792). Matching clip contrast still leaves luma error RMS of 7.86
vs 6.61 and 6.19. More output contrast by itself is insufficient.
At 540p the severe RGB error rate is 10,801 ppm vs 3,380 and 4,601.
The spatial and temporal deficits recur on both renderers, though
their sizes and distributions differ. These are single independent
quality captures. Use the station repeats above for the separate
repeatability and load qualification.

The [full-HD receipt](evidence/fullhd/provenance.json) identifies all
three engine manifests, inputs, providers and scores. The
[cycle measurements](evidence/fullhd/cycles.csv) and [per-class
histograms](MOTION_BINS.md) use the same image identities.

After generating the [full-HD input archives](CYCLES.md#bounded-full-hd-walk),
use the same frozen worker and phase builds as for station. Use a new
output directory. No energy samples are required for this quality check.

```sh
env THOR_JOBS=1 python3 -B "$V/walks.py" \
    "$BIN" "$PHASE" "$TURBINE" --cycles "$FULLHD" --dlss "$DLSS" --fsr4 "$FSR"
python3 -B "$V/scales.py" "$TURBINE" "$TURBINE/summary" --scene turbine
```
