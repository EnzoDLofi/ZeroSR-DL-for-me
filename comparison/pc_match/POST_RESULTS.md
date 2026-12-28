# Post-only motion at stabilized precision

This is the RW2 control for the [AB and AC comparisons](VELOCITY_RESULTS.md).
Their nine-path estimates keep variants of the same camera pan together.

**Keep this path experimental.** It reduces large picture errors on all 23
paired scenes and improves both static scenes beyond the vendor PSNR scores.
Every moving scene still loses PSNR to both integrated upscalers. Film grain
and filtered inputs respond differently. Use separate tests for each.

The [motion intervention](MOTION_CONTROL.md) isolates the value of replacing
the resolved vectors on four development cameras. It also measures how much
is missed if only existing motion is corrected.
The [repeated-pattern trial](CROSSINGS.md) tests an image-only correction
on the same public matrix and nine periodic camera paths.
The [velocity trial](VELOCITY_RESULTS.md) adds a short fit, learned
subpixel corrections and a separate readback of the packed field.
The [GN256 recheck](GN256.md) measures a small temporal improvement and a
consistent loss in contrast-matched high-frequency accuracy.

## What ran

The [index](evidence/rw2/index.json) binds the 6a5cd434 SR sources,
fixed worker, [independent spatial control](evidence/precision-control.json),
separate station timing, six original paths and earlier resize probe.
[Qualification](QUALIFY.md) used `--all --precision-control` with
post motion enabled. [Coverage](evidence/rw2/coverage.csv) shows 17 locks
and 14 enhanced frames on each 24-frame shot and the development game pilot.
The two reserved takes remain outside these results. The runtime uses
color history and the RGSS4 ledger. Only evaluators and integrated vendor
arms receive engine truth. Every RGSS4 arm sees the same current colors.

## Paired differences

These are equally weighted means on 20 station conditions and three
independent Cycles shots. The [per-condition table](evidence/rw2/deltas.csv)
also carries fixed, resize, exposure, odd-size and half-size diagnostics.
The means exclude these extra rows and any nested temporal windows. A
positive number means Zero measured higher. For PSNR this favors Zero.
Severe measures pixels with at least one channel off by 64 codes or more.
See the [metric protocol](PROTOCOL.md).

| Subtracted arm | PSNR dB | Registered flicker | Severe ppm | Contrast-matched high-frequency RMSE | Lost detail, points |
|---|---:|---:|---:|---:|---:|
| Same filter, motion off | +0.375 | −0.887 | −682 | −0.226 | −1.26 |
| Linux DLSS SR 310.9.16 | −1.700 | +4.559 | +3,705 | +1.143 | +8.40 |
| FSR 4.1.1 ML INT8 via FSR4-VK | −1.771 | +4.122 | +3,044 | +0.897 | +6.96 |

Against the precision control, high-frequency error improved 23 times
and PSNR improved 22 times. Lost detail rose slightly on the cut and
turn. Flicker rose on soft and upstream temporal inputs. Against the
vendors, the two PSNR wins were station-still and turbine-still. Flicker
was higher on every shot. The FSR comparison measures a Vulkan provider
on this NVIDIA laptop. Stock Radeon performance is still unknown.

| Station pan input | Change in dB | Flicker change | Lost detail, points |
|---|---:|---:|---:|
| Ordinary | +0.390 | −1.061 | −1.36 |
| Grain | +0.772 | −1.815 | −0.54 |
| Soft | −0.077 | +0.558 | −2.65 |
| Temporal AA | +0.208 | +0.499 | −5.08 |

## Stability in motion

The [same-window comparison](evidence/rw2/rows.csv) uses the lowest
attainable shared contrast across these arms. Counts per million below
are registered changes of at least 16 luma codes on frames 16–23.
These measure temporal variation. The pilot has no true high-resolution
target. Peer is the earlier qualified comparison worker in the index.
An added arm can lower the shared contrast. Compare within this table.

| Shot | Historical Zero | Peer | Trial | DLSS | FSR4-VK |
|---|---:|---:|---:|---:|---:|
| Game pilot | 12,208 | 6,751 | 8,366 | 2,712 | 3,300 |
| Turbine pan | 71,684 | 71,115 | 66,841 | 25,738 | 26,727 |
| Turbine walk | 65,225 | 65,790 | 63,311 | 27,912 | 27,837 |
| Turbine still | 3,246 | 114 | 388 | 0.17 | 5.54 |

The trial beats the peer on the two moving Cycles paths and regresses
on the pilot and still. For localization use the [paired transitions](evidence/rw2/edges.csv),
[joint tails](evidence/rw2/tail.csv), [phase profiles](evidence/rw2/profiles.csv)
and [source footprints](evidence/rw2/footprints.csv). Fit names distinguish raw,
split-window and matched comparisons. Avoid mixing thresholds across fits.

On the [six original paths](evidence/rw2/world.csv), all-frame flicker
improved against historical Zero by 0.441 on average. PSNR changed by
+0.050 dB and lost detail by +2.26 points. On the held object the
changes were −0.007 dB and +0.04 points. The original spatial controls
first failed verification because the precision filter had changed.
The rerun checked all 12 control sequences against the [separate capture](evidence/world/spatial.json).

## Cost and resizing

[GPU dispatch times](evidence/rw2/meter.json) come from four balanced
rounds of the same station pan on a GeForce RTX 3080 Laptop. Each arm
contributes 48 settled samples, frames 12–23. The trial worker and
images match the public run. The archived baseline is historical Zero.
All 16 runs matched their receipts.

| Arm | Median µs | p95 µs |
|---|---:|---:|
| Historical Zero | 1,976 | 2,036 |
| Trial | 2,800 | 2,900 |
| DLSS | 1,242 | 1,252 |
| FSR4-VK | 2,852 | 2,884 |

Counters include the whole machine during verification and replay.
No per-arm energy, game latency or display timing follows.

The [48-frame resize replay](evidence/rw2/resize.csv) uses a distinct
earlier worker. It tests actual centered renders selected by the
[layer policy](resize_policy.py) at the same timestamp and geometry.
Policy centered 47 frames under continuous changes and three with
12-frame holds. It gave 28.633 vs 26.403 dB for always-jittered rapid
resizing, both with zero locks. At 12-frame holds it gave 27.222 vs
27.083 dB, both with 17 locks. Always centered gave 28.692 and
28.863 dB respectively. The current policy helps rapid changes.
Short periods at stable size still pay for acquiring history.
