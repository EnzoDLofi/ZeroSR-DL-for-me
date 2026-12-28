# How much history is actually visible?

See the [first twelve paired captures](#station-wave-0) below.

This station-only diagnostic measures whether **observed input samples** can
supply the current display pixel. It knows the analytic scene, material pose,
depth, camera path, exact surface at each ray and every past projection. None
of these enter Zero. The output measures coverage and one explicit estimator.
It cannot bound every possible reconstruction, prove that a post-process can
obtain the same registration, or establish parity.

Build it separately. The ordinary station renderer compiles without the
diagnostic entry point. Use the exact benchmark provenance, preserve the
wave, and keep raw data in private scratch.

```sh
env THOR_JOBS=1 python3 -B "$V/build.py" "$WORK/geometry" --oracle
env THOR_JOBS=1 python3 -B "$V/test_oracle.py" "$WORK/geometry"
env THOR_JOBS=1 python3 -B "$V/oracle.py" \
    "$WORK/geometry" "$WORK/station-results/provenance.json" "$WORK/visibility"
```

By default this runs the six primary station paths with RGSS4 and centered
sampling. Use `--cases` and `--patterns` for subsets. When the
[verified cache](STATION.md#fast-controller-experiments) is available,
`--cache "$WORK/station-cache"` reuses the frozen target and RGSS inputs
while generating only other requested input patterns. A mismatched camera,
truth or source stream fails the run. The inputs are quantized exactly as in
the paired comparison. Whole and settled rows have separate denominators.
The audit file binds each result to its provider capture and raw counts.
A separate point pass runs the **ordinary renderer shader**, with its material,
camera and poses, at both the display center and each labeled input position.
It supplies donor first-hit IDs and a fresh center witness. After projection,
the CPU compares each non-HUD center with the independent stored capture.
A single difference rejects the run. Use the rendering GPU for geometry too.
A different driver's floating-point intersections may trip this guard.

The larger projection shader computes another analytic center. A disagreement
here may come from fused floating-point operations at an edge. Each difference
must be explained by a ray within 0.001 display pixel on each axis. The
program counts and excludes that point. An unexplained difference rejects
the run. An early direct comparison saw 68 discrepancies on the brake path
alone. This motivated the ordinary-program witness and independent check.
The final twelve audited cases have zero disagreements of either kind.

## Projecting samples

1. For each display-pixel center, intersect the analytic scene and locate the
   same point in each of the four latest camera poses. Transport the tram by
   its displacement and each row of foliage by its bend. Lag zero is the
   current frame. Stop at cuts and never synthesize a missing earlier frame.
2. For each age separately, test the continuous point against the scene
   observed at that time. Store whether it projected on screen and whether
   the first hit shared its surface and class. A surface hidden at age one
   can still contribute from age two. This avoids propagating an incorrect
   visibility flag through the history.
3. Use the actual displacement of that input to visit a 3×3 neighborhood at
   its lower resolution. Intersect each sample ray with the hypothesized
   target plane. Use its real motion to project the intersection into the
   display image. Keep the tap only if its projection lies in the destination
   pixel's half-open unit square. All geometry in this scene has constant
   world z except the horizontal ground, which uses constant world y.
4. Check the actual donor ray against the hypothesized surface, then check
   that the transported sample itself remains visible at its forward
   projection. Both use the original scene's analytic first-hit code and
   per-surface IDs. A tap must pass those checks and the continuous center
   test to be accepted. These checks use center geometry. They make no
   assumption that an antialiased or translucent pixel is pure.
5. Average accepted RGB taps in linear light, weight them equally, then
   encode to 8-bit sRGB. GPU prediction sees only the input colors and
   analytically projected geometry. After readback the CPU compares surface
   identities against the independent capture and scores against the
   256-sample target. The target's RGB never enters prediction.

All display pixels with any HUD coverage or a HUD center are excluded.
Source HUD samples are excluded from both projected estimators using their
near-depth marker. The simple bilinear control sees the complete source.
Glass, sparks, sensor noise and upstream filtering remain in the observed
colors, including when the underlying surface is visible. Translucent layers
retain the background motion. Visibility of that surface cannot restore an
independent moving reflection or repair a prefiltered sample.

## Reading the three tables

Rows named `all` cover non-HUD display pixels. The four transition states refer
to the immediately preceding view. `reset` has no prior donor, `entry` projects
outside that view, `uncovered` projects inside but hits a different surface,
and `visible` hits the same one. Each is exclusive. Coverage states, class
rows and the opaque/reactive split are separate overlapping breakdowns.
Do not add their denominators together.

* `coverage.csv` counts accepted current-only, prior-only, jointly supported
  and unsupported (`hole`) pixels. These four cells partition each row.
* `donors.csv` counts display pixels for each individual age. `eligible`
  survives timeline resets. `in_view` and `visible` describe the target
  center. `footprint` has a sample inside the pixel, `source` excludes input
  HUD samples, `identity` passes the donor surface test, and `reciprocal`
  also survives forward projection. `accepted` additionally requires center
  visibility. Counts are pixels with at least one such tap at that age.
* `errors.csv` scores only supported pixels and leaves empty endpoints blank.
  `current`, `prior` and `checked` use strictly visible current, strictly
  visible earlier and their pooled samples respectively. Compare these on
  `both` to keep their evaluated pixels identical. `unchecked` uses every
  geometrically aligned tap including occluders. `unchecked_on_checked`
  evaluates this same ablation on just the pixels supported by `checked`.
  `unchecked_prior` removes the current picture from the ablation.
  `bilinear` is a non-privileged recentered current-image interpolation in
  linear light. `filled` falls back to it at holes. Only those last two
  methods have guaranteed full coverage.

The test isolates spatial support and consistency. It does not search kernel
weights, optimize temporal sharpness, supply an inference budget or estimate a
human motion preference. The source footprint is a point except where the
capture intentionally includes area sampling, TAA, grain or compositing.
Even perfect registration of those colors can fail to match display radiance.

## Station wave 0

The [audit](evidence/visibility/audit.json) binds twelve captures to the
[six-path comparison](STATION_RESULTS.md). Each rotated-grid source and all
target witnesses came from the hash-checked cache. Each centered source was
regenerated and its hashes matched. Of 597,196,800 display centers over the
complete timelines, the HUD excluded 4,595,640. All 592,601,160 remaining
IDs matched, including a separate first-hit test on every accepted center.
The tables below concern frames 12–23, which include the mid-clip cut.

### Support

Fractions are means of [per-camera percentages](evidence/visibility/coverage.csv).
The first two columns compare holes with and without picture displacement.
The final three use the rotated grid and complete its coverage partition.

| Camera | Centered holes % | Shifted holes % | Current only % | Earlier only % | Both % |
|---|---:|---:|---:|---:|---:|
| Still | 56.14 | 11.21 | 0.48 | 44.88 | 43.44 |
| Pan | 29.27 | 9.48 | 9.08 | 46.55 | 34.89 |
| Walk | 15.57 | 12.95 | 10.53 | 42.99 | 33.52 |
| Turn | 14.51 | 13.67 | 10.03 | 42.38 | 33.92 |
| Brake | 31.77 | 12.21 | 6.38 | 43.82 | 37.58 |
| Cut | 24.04 | 17.79 | 14.38 | 38.20 | 29.63 |
| Mean | 28.55 | 12.88 | 8.48 | 43.14 | 35.50 |

At 1.5× the current input contains four samples per nine output pixels.
On a locked camera a centered image repeats that same footprint. Shifting
the picture addresses many of the other pixels, with some duplication.
Camera motion itself can also change which cells the source visits, as the
smaller gap on the turn shows.

Across pooled [eligible donors](evidence/visibility/donors.csv), the
rotated-grid acceptance fractions were 43.98%, 41.92%, 41.03% and 40.48%
at ages zero through three. Each age counts a pixel at most once. A pixel
may accept several ages. For the 5,476,345 display centers uncovered since
the preceding view, that prior picture was always rejected. Yet 18.09% of
the eligible age-two and 22.78% of age-three projections supplied a usable
sample. A rule that drops all older samples after a single occlusion would
lose some real support.

### What strict visibility buys

The [error table](evidence/visibility/errors.csv) includes three distinct
populations. All values below are RGB PSNR in dB, averaged over populated
clips using the rotated grid.

* **Support from both current and prior frames.** On these identical pixels
  the current-only, prior-only and pooled estimates gave 28.60, 27.75 and
  30.91 dB. The corresponding pan values were 27.85, 28.77 and 31.62 dB.
* **Any accepted sample.** Comparing unchecked and checked estimates on
  exactly these pixels gave 27.80 and 28.91 dB. At freshly uncovered
  surfaces the improvement was 20.04 to 28.89 dB. The mean severe count
  there fell from 56,678 to 6,509 per million supported pixels. But on
  narrow wires it rose from 41,811 to 50,346, and wire PSNR fell from
  21.55 to 20.95 dB. Foliage dropped from 28.68 to 27.95 dB. A target
  whose center hits a wire may legitimately contain substantial
  background radiance in its area integral.
* **Every non-HUD pixel.** With bilinear replacement of holes, the explicit
  estimator gave 28.67 versus 28.50 dB for recentered bilinear alone.
  It gained 2.45 dB at rest and 1.25 on the pan. It lost 2.10 dB on the
  turn and 2.31 on the cut, both of which had translucent effects and
  sparks. This comparison does not isolate the cause. Both timelines
  have other differences, including their cameras and cuts.

These tests support independent confidence per earlier sample, a separate
mixed-coverage policy for thin edges and a fallback for layers whose
motion differs. A flat average of correctly registered visible taps alone
still leaves substantial error. An actual post-only candidate must be
evaluated against the complete timeline, including holes and HUD.
