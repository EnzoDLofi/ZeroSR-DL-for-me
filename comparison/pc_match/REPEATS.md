# When a pan repeats at the jitter period

The [AA trial](CROSSINGS.md) shows different outcomes on exact and
slightly drifting repeats. Recompute the differences from this directory
with `python3 -B repeat_delta.py evidence/rw2 evidence/aa`.
The [AB velocity trial](VELOCITY_RESULTS.md) adds gains on the broad
band and exposes a serious reverse-pan failure in the double strip.

The [AC crossing and history trial](VELOCITY_RESULTS.md) reduces RMS
error, registered change, peak change and severe pixels in the flat
band in all nine cases against RW2. On the 455 × 255 reverse double
strip AB added 12,595 severe pixels. AC removes 205 and lowers RMS
error by 0.131 codes. Some other strips suffer. The 512 × 288 matched
tilted and double strips add 561 and 267 severe pixels, respectively.
All [864 full displays](evidence/ac/transferred.json) match across the
instrumented and comparison workers. There are 68 support-count changes
and no change in the phase decisions.

Run `python3 -B repeat_delta.py evidence/rw2 evidence/ac` to check all 81 rows.

A four-phase repeat can mean a stationary feature. It can also mean that
the camera travelled one slat spacing in four frames. [This chart](repeat_pan.py)
gives the observer only projected colour and the four phase labels.
The camera displacement, plate geometry and reference stay in the evaluator.

## Reading the nine strips

All clips have 24 frames at 30 Hz and a 768 × 432 display. Source sizes are
512 × 288, 384 × 216 and 455 × 255. The camera moves by 8, 8.125 or −6 display
pixels per frame. At the first and third speeds the geometry repeats after
exactly four frames. At the second speed the return is half a display pixel
away. The frame has the following bands from top to bottom.

* **Anchor** gives a nonrepeating texture to the motion estimator.
* **Flat, slats, tilted, double, bright** span one, four, six, eleven and seven
  stripe periods in four matched camera steps. The shader sees point samples.
  The target integrates the exact horizontal coverage over a pixel and averages
  four vertical subsamples. Its low-amplitude shading uses the centre value.
* **Light and bias** share a brightness cycle. Light has that cycle in the
  target. Bias has none. Their observed interiors match at 1.5× and 2×.
  This deliberate ambiguity exposes the cost of favoring either interpretation.
  The odd source can sample the two bands at different heights.
* **Panel** puts fixed strokes over moving texture, changes them at frame 15
  and removes them at 19. Neither the display positions nor the timing of
  the strokes depends on the camera jitter.

The target uses 8-bit display codes. Anchor, lighting, panel and background
texture use centre samples. Each score covers 704 × 24 interior pixels per
band on frames 12–23. Error is the RMS luma residual in code levels. Change
is RMS change of the residual between successive frames. Registration uses
the actual horizontal translation, with linear sampling for fractional steps.
The last three bands use screen coordinates, including the background around
the indicator. Peak is the largest per-transition RMS. Severe counts pixels
with an error of at least 64 codes in any RGB channel. Inspect each band
separately. A smaller error can come with a larger temporal change.

## Running the comparison

Use two fixed post-capable desktop replay executables with the same source
revision, settings and compiler apart from the named change. Build each
with `ZERO_POST_MOTION=1` as in [the motion intervention](MOTION_CONTROL.md).
Use workers that write one `state_frame` row per input and leave any
diagnostic motion override unset. Enable the Khronos validation layer and
choose an isolated Vulkan driver. Use an output path that does not already
exist. These commands assume a software driver. Add `--gpu` after `run`
for hardware Vulkan.

```sh
p=comparison/pc_match
env THOR_JOBS=1 python3 -B "$p/repeat_pan.py" \
    "$OUT" --arm base "$BASE" --arm trial "$TRIAL"
env THOR_JOBS=1 python3 -B "$p/repeat_pan.py" \
    "$CHECK" --arm base "$BASE" --arm trial "$TRIAL" --ordinary
```

`--quick` selects the exact 1.5× shot. The full pass includes all nine
conditions. The ordinary pass requires equal output bytes with post motion
disabled. Validation, the accepted-source order, motion count and shared
state sequence are checked before comparing pictures. The report binds
worker, script, images and ledger digests. These synthetic sensitivity tests
do not use the reserved game takes.

## Comparing an older worker

The earlier fixed executables used for vendor qualification write the
phase trace and cumulative counts. Their replay tool predates the separate
accepted-frame rows. Preserve those executables. Apply the same shader
change to a pair with those rows and run both passes above first.
[Transfer](repeat_transfer.py) regenerates all nine charts, runs each fixed
executable again with motion on and off, checks validation, ordered labels,
lock counts, rotations and post-motion coverage, then requires exact output
bytes and recomputed scores against the corresponding instrumented worker.
Each reported change in vote support is retained even when the chosen
phase agrees. Source acceptance per draw comes from the instrumented pair.

```sh
env THOR_JOBS=1 python3 -B "$p/repeat_transfer.py" \
    "$FIXED_BASE" "$FIXED_TRIAL" "$OUT" "$CHECK" "$TRANSFER"
```
