# Moving machinery, 27 December 2026

**The gap is largest in motion.** On the pan and walk, Zero averaged
26.57 dB, DLSS 28.83 and FSR 29.58 on the same four input phases. Zero
tracked almost twice the change in luma error. At rest it reached 31.34 dB
and landed between the two integrated results. It still had 4,046 pixels
with recurring 16-code swings. This test gives us separate targets for
registration in motion and phase stability at rest.

## Compared builds

The [engine recipe](CYCLES.md) used Blender 5.3.1 build `6dba84d904e6`
on CPU and a GeForce RTX 3080 Laptop GPU with Linux driver 620.85.02 for
the replays. The [capture index](evidence/turbine/provenance.json) contains
all inputs, references and output identities, engine witnesses, shader
and executable hashes, provider contexts and the Zero options. The
baseline `71265aba6c8b` is the same ZeroSR grid-any compositor executable as
the [station](STATION_RESULTS.md), at revision `160ba1a0`, sharpness zero.

DLSS means native Linux NGX Super Resolution 310.9.16. FSR means AMD
4.1.1 INT8 through the [Vulkan compatibility provider](README.md#setup).
Its log identified the exact sRGB path and 12 model passes on each trace.
The provider build verified 618 payloads. This is a compatibility result
on NVIDIA. We have no stock Radeon result.

The source had one sample per 768×432 pixel. The target averaged 16 linear
samples per 1152×648 pixel. Only the integrated providers received the
engine motion, reversed depth, exposure and zero reactive mask. All used
the same RGSS4 input, except the explicit centered and Halton controls.
Zero saw only RGB and labels. The four-sample native baseline renders
directly at display resolution. The engine capture has no HUD.

The highest absolute errors in the camera and pass checks were 0.000012
pixel of lens displacement, 0.000489 pixel of motion, 0.002686 pixel at the
99th percentile of projected hit displacement and 0.075272 pixel for its
worst ray. The depth check had zero error. A separate [walk
preflight](evidence/turbine/walk-preflight.json) supplied neither reference
nor scores. Both Zero binaries and both integrated providers reproduced
their corresponding preflight images exactly in the main comparison.

## Image fidelity

The [quality table](evidence/turbine/quality.csv) scores 24 frames at
30 Hz per path. The values here are equal-weight means across pan, walk
and still for frames 12–23. The sequences share one set of mesh designs.
Treat this as three specific diagnostics. There is no independent estimate
of performance in games.

| Method | PSNR dB | Flicker | Severe ppm | Aligned detail | Matched luma RMSE |
|---|---:|---:|---:|---:|---:|
| Native, four samples | 33.19 | 4.38 | 1,996 | 1.031 | 5.23 |
| Zero, centered spatial | 26.41 | 8.26 | 13,590 | 0.542 | 12.31 |
| Zero, shifted current only, recentered | 26.63 | 12.69 | 11,735 | 0.443 | 12.23 |
| Zero, temporal | 28.16 | 8.66 | 8,406 | 0.587 | 10.37 |
| DLSS | 29.77 | 4.34 | 4,069 | 0.605 | 8.18 |
| FSR | 30.14 | 4.40 | 4,176 | 0.624 | 8.00 |
| DLSS, Halton | 29.98 | 4.41 | 4,072 | 0.609 | 8.03 |
| FSR, Halton | 30.35 | 4.39 | 3,893 | 0.629 | 7.83 |

[Metric definitions](README.md#reading-the-score) distinguish the
registered flicker score from raw frame differences and distinguish
aligned detail from contrast. The current-only arm takes a separate
spatial output and resamples it onto the target grid. The temporal arm
uses its own startup and lock behavior.

* **Pan and walk.** Accumulation improved the walk by 0.11 dB over
  recentered current only, but lost 0.21 dB on pan. It improved flicker
  by 0.52 and 0.44 codes respectively. The moving-path mean stayed at
  11.67 codes versus 6.21 for DLSS and 6.24 for FSR.
* **Still.** Zero scored 31.34 dB and 2.63 flicker, DLSS 31.64 and 0.62,
  FSR 31.25 and 0.73. With no shift the picture repeats. Centered spatial
  Zero has zero flicker but only 26.41 dB. The longer Halton period
  raised DLSS to 32.55 dB and FSR to 32.05 dB.
* **Vendor signals.** Removing motion on the moving pair dropped DLSS
  from 28.83 to 24.75 dB and FSR from 29.58 to 25.86. Flattening depth
  with valid motion gave 28.10 and 28.86 dB. Removing both signals gave
  the same scores as removing motion. Omitting the zero reactive mask
  left the registered scores unchanged. The side-channel ablations are
  diagnostic. Their scores do not replace normal integrations.
* **Visibility.** In [first exposures](evidence/turbine/exposure.csv) on
  the pan, 14.46% of the 177,655 samples retained at least 16 codes
  toward the old occluder with Zero, compared with 11.73% and 9.52% with
  DLSS and FSR. On walk the fractions were 8.72%, 8.39% and 7.43% across
  345,104 samples. The stationary path had no such events.
* **Geometry.** Across the three paths the [fine grid and rails](evidence/turbine/classes.csv)
  scored 26.79 dB with Zero versus 29.07 and 29.06. For the rotor the
  values were 29.12, 29.74 and 30.38. Zero retained more aligned rotor
  detail (0.658 versus 0.623 for both competitors) alongside greater
  flicker (6.87 versus 3.06 and 3.44).

## Three-cycle error

The [tracking protocol](PHASE.md) checks all twelve settled frames on the
same surface. Of 746,496 endpoint pixels, 525,863 on the pan, 505,264 on
the walk and every stationary pixel survived. See the [cycle table](evidence/turbine/cycles.csv)
for motion subsets, object classes, quarter-rate and half-rate components,
raw luma and normalized contrast.

| Path | Periodic RMS, Zero / DLSS / FSR | Recurring swings per million, Zero / DLSS / FSR |
|---|---:|---:|
| Pan | 2.903 / 1.401 / 1.531 | 7,068 / 1,320 / 1,616 |
| Walk | 3.200 / 1.382 / 1.519 | 7,946 / 1,077 / 1,795 |
| Still | 1.402 / 0.390 / 0.528 | 5,420 / 0 / 17 |

Moving tracks can have substantial periodic RMS even with poor agreement
between cycles. Zero's average cross-cycle product was negative on the pan
and walk. At rest it was +1.776 codes². A swing counts only if the same
pair of phases differs by at least 16 luma codes in the same direction
in all three cycles. At rest, 2,650 opaque, 532 wire, 832 rotor and 32
carriage pixels met this test with Zero. DLSS had zero such pixels and
FSR had 13. The stationary rotor had the highest rate within its class.
A targeted still check should include opaque boundaries and the blades.

## Controller decisions

Each [comparison](evidence/controllers/turbine/comparison.json) requires
the same engine streams, reference, scoring programs and original report
hash. The `bba27e6f` control reproduced every original Zero temporal image.
The candidates use those same three paths. Their scores inform development
and cannot serve as unopened holdouts for the next candidate.

* **Registration `r6`.** The [settled scores](evidence/controllers/turbine/quality.csv)
  lost 0.207 dB on pan and 0.061 on walk, with flicker increasing on both.
  The still image was unchanged. Keep this candidate disabled.
* **404-parameter refit.** Mean change was +0.028 dB, −0.062 flicker,
  −118 severe ppm and −0.005 aligned detail. Both moving scenes improved
  in PSNR and flicker. The still lost 0.005 dB. [Periodic RMS](evidence/controllers/turbine/cycles.csv)
  improved by 0.011 code raw and 0.005 after contrast matching. Recurring
  swings rose by 55 ppm raw and 6 ppm matched. A slight mean improvement
  leaves the recurring artifacts in place.
* **Startup preview.** With `recenter=1` on the control binary, mean
  [frames 0–6](evidence/controllers/turbine/windows.csv) improved from
  24.02 to 26.31 dB and from 19.76 to 14.33 flicker. Severe pixels fell
  from 24,785 to 13,643 ppm. The [original lock windows](evidence/turbine/windows.csv)
  remained intact with 17 temporal dispatches out of 24 per path.
  Settled scores were unchanged. Keep screen-fixed HUD tests separate
  before considering the preview for general use. To repeat it use a
  `build.py --chain` directory whose manifest declares the option and pass
  `--recenter` to `cycles_capture.py run` on the paired candidate.

## Repeats, timing and power

All [nine pan repeats](evidence/turbine/repeats.csv) matched their retained
images byte for byte. Each method appeared first once across three rounds.
All three blind review packages were encoded and decoded with matching
RGB hashes for 216 frames. This includes the packed still and walk inputs.
We have no human ratings.

The [dispatch table](evidence/turbine/timing.csv) gives per-path GPU
timestamps. Across the three paths the mean of settled median dispatches
was 850 µs for temporal Zero, 668 µs for DLSS and 1,233 µs for FSR. In
the three pan repeats those medians spanned 690–798, 638.8–639.3 and
1,098–1,313 µs respectively. Provider and compositor boundaries differ.

The [shared counter log](evidence/turbine/shared_energy.json) covered
8.285 seconds across nine fresh processes and their checks, accumulating
405.9 J on the NVIDIA device and 594.5 J on the CPU package. Graphics and
compute clients were present at all eighteen samples. The [meter
boundaries](METER.md) include other workloads. No battery, per-method
power, end-to-end latency or handheld throughput inference is justified.
