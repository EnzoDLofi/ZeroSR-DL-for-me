# Which severe changes coincide?

The [public cross-check](../QUALIFY.md#inspect-motion-held-objects-and-uncertainty)
accepts `--tails`. Add `--field` for an independent flow readback. That
option implies `--tails`. This procedure uses only the named pilot and
three rendered Cycles paths. All frame streams, traces and keys stay on
owner-controlled storage. A successful run discards the extra picture
streams after verifying their hashes.

## What the counts mean

Read `bounds/tail.csv` by case, fit, threshold and group. Rows count
screen pixel pairs. One object may contribute many pixels for many
frames. Group denominators vary with visibility and speed.

* Pilot disagreement measures the magnitude of luma change after
  reprojecting the preceding picture using recorded renderer motion.
  Prior and current camera depths must agree within 5%. No independent
  RGB target exists. A consistent reconstruction can still be blurry.
* Cycles measures change in signed error against its supersampled RGB
  target. The previous nearest center must have the same class and
  instance. Fractional taps can straddle an object boundary. The pure
  group requires identity on every contributor with positive weight.
* The analysis uses pairs ending at frames 16–23, with thresholds of
  16 or 32 sRGB luma codes. `raw` keeps native output. `split` calibrates
  the [gradient adjustment](SPLIT.md) on 8–15. `exact` calibrates on
  16–23. Both use the lowest measured gradient across the entire cohort
  in that calibration window. The main profile also retains the vendor
  targets for sensitivity analysis. Only compare methods in one cohort.
* The trial, DLSS, FSR4-VK and historical Zero are measured at the
  same positions. `trial_both_below` counts threshold crossings by the
  trial where both integrated providers stay below threshold.
  `below_both_above` counts the reverse case. `all_three` counts all
  three crossing together. `trial_only` requires the historical Zero
  below threshold as well. `zero_only` requires that only the historical
  Zero cross. Exceeding threshold is a measured event. In the absence
  of truth it cannot establish a wrong pixel.
* `tails/SCENE/votes.csv` contains the entire joint distribution. The
  16 count columns correspond to a four-bit number. Trial is bit 0,
  DLSS bit 1, FSR4-VK bit 2 and historical Zero bit 3. Each bit is one
  when that method reaches the threshold. Column zero records all four
  below it. The NumPy implementation checks every arm and late frame
  against the separate C++ scorer for pair counts, sums of absolute
  changes, gradient sums and threshold counts. The two scorers use the
  exact dyadic fit coefficient from the 18-step bisection. The displayed
  decimal can differ from that coefficient by the last binary digit.

## Geometry and signal labels

The current-edge mask uses an absolute difference of at least 16 luma
codes to a cardinal neighbor in the shared centered spatial control.
Both-edges requires this also on the bilinearly projected prior contrast
map. New-edge means that the second test failed. This does not identify
which surfaces became visible. Across and along compare absolute dot
and cross products of the control's centered spatial gradient and
reference flow. These directions require speed ≥0.25 output pixels
per frame and a two-pixel gradient length of at least 16. The slower or
lower-gradient pairs remain uncertain.

`color/*` uses a [color-only indicator](FOOTPRINTS.md) calculated
directly on the original shifted image. Bilinear luma weights are
1/4, 1/2, 1/4. Each axis compares the center with neighbors one source
pixel to either side. The larger of two same-sign opposing minima is
the ridge strength. Values from 8 to below 24 form the moderate ridge
group. Values of 24 or more form the strong ridge group. An edge has
a directional difference of at least 8 without qualifying as a ridge.
Quiet is the remainder. No motion or depth enters that indicator.

## Optional flow readback

A second isolated run receives only the same input colors, labels and
the `state=state` switch. The trial binary, all displayed bytes and lock
count must match. Each of the nine closing frames must have a current
flow update. [field.py](field.py) decodes the existing half-precision
flow plane at one vector per 2×2 source cell. It selects the same cell
as the compositor from the unshifted output coordinate. Error is the
Euclidean distance from recorded backward motion in output pixels.
The pilot's reference comes from the corresponding low-resolution
renderer tap. Cycles supplies motion at output resolution.

The accompanying `moving-edge` mask uses reference speed above 0.5 and
contrast above 8 on the Cycles target or the centered pilot control.
The `flow-off` subset has an estimated speed of at most 0.5. The
`zero-count` subset has a zero accumulator history count. Neither
condition proves that the optional motion pass ran on the pixel.
`edge-error/*` partitions this mask by motion error. Within the
lowest bin, below 0.25 pixels, `accurate/*` adds the color categories
and a separate both-edges test. The full error distribution can reflect
lighting changes, transparency, object boundaries and correlated sampling
as well as estimator error. Inspect measured scene differences before
changing any controller or shipping threshold.
