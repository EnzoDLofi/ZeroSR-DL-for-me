# Paired compositor checks

## What the public controls show

The [baseline](evidence/placement/baseline.csv) reproduces the displayed
bytes of all 60 published station outputs across 20 cases. The centered
and accumulated arms also match on all 40 runs that alternate two
independent Vulkan input images under the live replay code. They match
on RGBA, phase verdicts, cumulative locks and vote counts before any
post HUD. This diagnostic uses a simulated 30 Hz clock and no physical
NPU or presentation. The current-only recentered control is a separate
spatial run followed by the existing offline recenter filter.

The [MC6 trial](evidence/placement/mc6.csv) is a local development worker
identified in [the run manifest](evidence/placement/provenance.json).
It has eight matching fixed and indexed checks. Its four pan inputs keep
the same 256-sample truth, camera, depth, motion and ledger. They change
the input filter or noise. The soft control also changes reactive
coverage on the renderer side, which Zero does not receive. The temporal
control includes an upstream history blend. The grain control adds a
repeatable sequence in linear light. Neither effect is in the target.

| Settled RGSS frames 12–23 | Baseline PSNR | MC6 PSNR | Baseline flicker | MC6 flicker |
|---|---:|---:|---:|---:|
| Pan | 28.21 | 28.47 | 11.02 | 10.15 |
| Soft coverage | 30.86 | 30.69 | 6.96 | 6.32 |
| Upstream temporal filter | 28.60 | 28.41 | 6.48 | 5.85 |
| Stochastic grain | 26.41 | 27.03 | 14.36 | 12.75 |

The trial improves flicker across these inputs and loses settled PSNR
on the two filtered cases. See the [phase breakdown](evidence/placement/mc6-cycles.csv)
for both native and matched contrast. These observations concern one
camera pan with controlled variants.

## Guarded startup placement

The option tested here is the existing MC6 `recenter=1` preview on the
temporal arm. The [paired results](evidence/placement/startup.csv)
toggle that one option. On each static-size clip the option changes
exactly frames 0–6. No locked output, lock history, temporal verdict or
vote count changes. With genuine RGSS projection all 20 conditions
improve during those seven frames. The median paired PSNR change is
+1.88 dB, spanning +1.34 to +3.29. Registered residual flicker falls
by a median 2.57 codes and severe errors by 7,125 pixels per million.
Matched-contrast luma RMSE also falls on each case.

**Two conditions matter for a default.** In the fixed-UI pan the same
placement increases HUD MAE by 0.74 code. On the shifted-UI pan HUD MAE
falls by 1.46 codes. Post-composited UI is a separate condition. Motion
of a world sample does not determine whether the HUD moved.

Second, the negative controls deliberately keep the active label and
draw-count evidence while sending centered imagery or the preceding
phase. On pan, still and fast turn those cases **lose 2.14–2.43 dB**
during startup. A lock count cannot prove that pixels followed a label.
This supports testing the preview when the actual projection and frame
identity are independently established. An unverified label, an
untouched HUD and an unrelated game remain material risks.

In the [resize test](evidence/placement/resize.csv) the slower schedule
changes 28 of 48 frames. Whole-run PSNR improves from 27.08 to 28.47 dB
and registered residual flicker from 12.90 to 10.66 codes. The preview
skips the first image after a change. With a different size every frame
only frame 0 changes. Neither worker locks on that schedule.

## Shared-load timing

The [balanced comparison](evidence/placement/timing.json) covers the
same 24-frame RGSS pan at 1280×720 to 1920×1080. All four workers
occupied each position once. Within a round each possible pair of
distinct consecutive workers occurred once across the four rounds.
The GPU samples bracket the scaler work as described in [METER.md](METER.md).
The controller is MC6 with preview off. Vendor workers are the corrected
adapters with the original station camera setting.

| Worker | First 7 frames median ms | Last 12 median ms | Last 12 p95 ms |
|---|---:|---:|---:|
| Baseline | 3.68 | 4.18 | 6.30 |
| MC6 | 3.71 | 4.49 | 7.39 |
| DLSS Quality | 3.63 | 3.55 | 5.27 |
| FSR4-VK INT8 | 10.17 | 8.70 | 12.65 |

The first strict attempt stopped at run 8 on changed FSR4-VK output.
It differed on 2,151 of 49,766,400 pixels, with a largest channel delta
of 11. That partial run contributes no timing samples. The complete
run retained vendor drift as an explicit outcome and compared changed
renders to the verified originals after closing the counter interval.
Both Zero workers and DLSS reproduced all images. Two FSR4-VK repeats
changed. Their largest channel differences reached 108 and 91, with
32 and 35 pixels respectively reaching a 64-code difference. Mean
absolute RGB differences were 0.043 and 0.072 code.

All 32 measurement endpoints had other graphics and compute clients.
Utilization ranged from 31% to 99%. The 39.63 s shared interval averaged
84.7 W across the GPU and 73.4 W across the measured CPU package. It
includes worker startup, transfer, readback, validation and competing
loads. Per-worker power, isolated speed, end-to-end latency and handheld
performance remain unknown.

## Reproduce

Use the [transition build](TRANSITIONS.md) with `--phase` added. Use a
private directory and the same source and staging tree when checking a
named candidate. In the commands below BIN is the trial pair, CONTROL
contains the fixed baseline and both corrected adapters, and DRS points
at the archived continuous-size report directory. ANCHORS contains
the original verified DLSS and FSR4-VK station-pan RGBA streams.

```sh
V=comparison/pc_match
run_pc_check() {
    local tool="$1"
    shift
    env THOR_JOBS=1 python3 -B "$V/$tool.py" "$BIN" "$WORK/$tool" "$@"
}
run_pc_check path_check --all
run_pc_check preview --all --reference-temp "$WORK"
env THOR_JOBS=1 python3 -B "$V/preview_drs.py" \
    "$BIN" "$DRS" "$WORK/preview-drs" --arm-temp "$WORK"
env THOR_JOBS=1 python3 -B "$V/paired_meter.py" \
    "$CONTROL" "$BIN" "$WORK/path_check/report.json" "$WORK/timing" \
    --dlss "$DLSS" --fsr4 "$FSR" --energy-index 0 --measure-drift "$ANCHORS"
```

Without `--all` the path check covers four inputs and the startup
check covers nine plus six negatives. Use `--rescore` on the path
check to recompute the original scores even on byte-exact matches.
Without `--measure-drift`, a change in any repeated output stops
the timing study. Keep the startup and screening stages separate
from a sealed evaluation.
