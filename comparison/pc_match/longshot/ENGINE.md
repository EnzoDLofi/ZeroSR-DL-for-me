# Stability with and without measured truth

**The new controllers reduced residuals on the private pilot and the
stationary engine shot. Each worsened large moving errors during the
engine walk.** These are tuning diagnostics. Keep the additional game
takes separate until a controller is fixed.

## Independent signals

The [private pilot](PILOT.md) compares current output with the previous
output sampled at the motion-warped location. It has no independent
target. Real lighting and visibility changes can contribute to a large
difference.

The [Cycles cases](../CYCLES_RESULTS.md) have 16-sample linear-light
references. For these measurements, subtract the target's 8-bit sRGB
luma from reconstructed luma at each center first. Measure temporal
change in this **error**. A fixture that intentionally flashes between
three brightness levels now gets zero residual if it follows the true
lighting, and a 25-code residual if it stays fixed.

The Cycles pairs use the renderer's unjittered motion at output
resolution and require the nearest projected center in the preceding
image to have the same object instance and material class. The current
input footprint also has to be in bounds. Fractional trajectories
interpolate only motion from the same object, normalized by retained
weight. All available bilinear donors contribute to luma. The independent
NumPy checker requires identical raw pair and threshold counts to the C++
scorer. Sums allow 1e−12 relative or 1e−7 absolute differences for
reduction order. All three 24-frame shots were replayed on the host.
The compositor worker receives only RGBA and the four-phase labels.

Both tests use the [same edge diagnostic](SPLIT.md). Matching operates
on display pixels before subtracting truth. Each pair's gradient is
the mean of absolute luma differences to the lower and right neighbors.
Speed and discontinuity bins use the common low-resolution inputs.
The full-resolution references are confined to scoring.

## What transferred

Read each cell as mean change in luma codes followed by the count per
million at or above 16 codes, for pairs ending at frames 16–23. The
pilot column uses the smoother provider as the gradient target. For
Cycles, the comparison uses the lowest gradient across the ten measured
outputs in each shot. The script leaves a vendor target unreachable
by smoothing alone marked `unmatched` in the first pass. No sharpening
is used. The cameras have different content and the columns use
different residuals, so compare methods **within** a column.

| Arm | Pilot, G 2.5751 | Pan, G 4.8199 | Walk, G 4.4795 | Still, G 5.4850 |
|---|---:|---:|---:|---:|
| Zero control | 2.038 / 12,390 | 3.835 / 71,310 | 3.639 / 65,705 | 0.524 / 3,246 |
| ft2 | 1.780 / 8,266 | 3.728 / 71,797 | 3.721 / 71,242 | 0.128 / 114 |
| ft6 | 1.701 / 7,372 | 3.748 / 72,843 | 3.786 / 72,970 | 0.128 / 114 |
| ft8 | 1.706 / 7,280 | 3.745 / 72,677 | 3.786 / 72,930 | 0.128 / 114 |
| ft14 | 1.701 / 7,471 | 3.791 / 73,406 | 3.780 / 72,642 | 0.128 / 114 |
| fd12 | 1.822 / 12,240 | 3.763 / 71,661 | 3.658 / 68,411 | 0.128 / 114 |
| Native Linux DLSS SR | 1.019 / 2,741 | 1.893 / 25,774 | 1.927 / 27,834 | 0.143 / 0 |
| FSR 4.1.1 INT8 compatibility | 1.068 / 3,342 | 2.078 / 26,788 | 2.030 / 27,742 | 0.189 / 6 |

The [controller record](../evidence/longshot/motion-suite.json) includes
the candidate hashes, fx4 and fw5 Cycles controls, threshold rates,
phase values, temporal blocks and spatial footprints. The pilot vendor
cells come from the [same frozen comparison](../evidence/longshot/split.json).
The held-out game takes are absent from both. The two motion scenes
move machinery and camera together. A single still-scene mean below
the vendor means does not establish a quality or performance ranking.

* **Speed.** On the pilot, ft6 removed a net 28,137 severe events at
  matched gradient. Of those, 24,072 were at 1–3 output pixels per
  frame. On the walk the same speed bins removed just 314 events.
  Speeds of at least 3 added 40,379. This suggests a check on how
  far the estimated surface is moving before combining older taps.
  Renderer speed is available only to this offline test.
* **History.** Pilot ft8 relieved a net 27,834 events with eight
  consecutive valid backward steps and added 898 events with only
  one. In the walk, matching the preceding object still allowed
  high errors at mixed boundaries.
* **Stationary onset.** With ft6 the first four pairs after frame 7
  averaged 2.857 codes of error change at rest. Frames 12–15 averaged
  0.209 and 16–23 averaged 0.128. The 16-frame phase statistic contains
  that initial movement. Use the separate four-frame blocks to evaluate
  settlement.
* **Identity.** During the pan, nominal Zero's raw current MAE was
  2.397 with an unmixed previous footprint and 15.191 with mixed
  donors. On 297,055 samples where the preceding nearest center's
  object changed, nominal Zero measured 14.600, fd12 14.040, DLSS
  10.866 and FSR 10.083. Those samples are excluded from temporal
  pairs. Identity changes can include occlusions, missing tracking
  and raster transitions. They cannot prove every newly visible pixel.

The [input sample analysis](FOOTPRINTS.md) measures actual donor
coverage and opposing boundaries on the walk with a later controller set.

## Local use

Set `L` as in [the private instructions](README.md). Set `CACHE` and
`REPLAY` to the verified `cycles-v2` and `turbine-base` roots in the
[retained set](../RETAINED.md). Each path is a direct local directory.
The example uses a new output in owner-only scratch.

```sh
env THOR_JOBS=1 python3 -B "$L/engine_split.py" \
    "$CACHE/turbine-walk" "$REPLAY/turbine-walk" "$WORK/walk" \
    --binary trial "$CANDIDATE" --minimum
```

Select `turbine-pan`, `turbine-walk` or `turbine-still`, repeating
`--binary NAME PATH` for each candidate. `--retain` keeps the new
candidate images. `--minimum` optionally runs the lower target on
the same outputs and verifies identical raw metrics. The reference,
camera record, composition settings and hash-checked vendor replays are
reused. No new render or vendor runtime is needed. The same `--minimum`
option on the pilot runner uses every selected stream plus the two
providers. Changing the set may change the target.

In the compact report `minimum` rows are the same-window diagnostic
on that lower target. `profiles` use it for Cycles and the vendor fit
for the pilot. The first four values after scene and arm correspond to
pairs ending at frames 8–11, 12–15, 16–19 and 20–23. The remaining
nine give net extra late severe counts by [speed bin](SPLIT.md).
Zeros cover both unchanged and empty bins. `footprints` contains raw
spatial MAE and threshold rates for pure and mixed prior bilinear
supports, changed identities and projections leaving the frame.
Only pure and mixed supports have temporal residuals.

To recheck the local suite, pass the original completed analysis
directories to the following command. This verifies their raw trace
and metric hashes, the earlier capture receipts, candidate consistency
and the derived summaries. It only needs a CPU.

```sh
python3 -B "$L/motion_suite.py" "$WORK/recheck.json" \
    "$WORK/pilot-ft" "$WORK/turbine-pan-ft" "$WORK/turbine-walk-ft" \
    "$WORK/turbine-still-ft"
cmp "$WORK/recheck.json" "$L/../evidence/longshot/motion-suite.json"
```
