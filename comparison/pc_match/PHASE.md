# Does a four-frame error repeat?

The standard [registered flicker](README.md#reading-the-score) measures
the difference in error between successive pictures. This additional test
asks whether an error returns on the **same input phase** over three
cycles. It uses the same six station paths, exact source images and display
times. It evaluates each method on the same tracked surfaces.

## Run on a fresh controller

Build the CPU diagnostic separately, then use the [verified station
cache](STATION.md#fast-controller-experiments). `CONTROL` is the baseline
`chain_replay` executable. `CANDIDATE` is the new one. Both remain local.

```sh
env THOR_JOBS=1 python3 -B "$V/build.py" \
    "$WORK/phase" --phase
python3 -B "$V/test_phase.py" "$WORK/phase"
env THOR_JOBS=1 python3 -B "$V/station_cache.py" run \
    "$WORK/station-cache" "$CONTROL" "$WORK/station-bin" "$WORK/original" \
    --expect-identical --phase-bin "$WORK/phase" --phase-matched
env THOR_JOBS=1 python3 -B "$V/station_cache.py" run \
    "$WORK/station-cache" "$CANDIDATE" "$WORK/station-bin" "$WORK/successor" \
    --phase-bin "$WORK/phase" --phase-matched
python3 -B "$V/controllers.py" "$V/evidence/station/provenance.json" \
    "$WORK/comparison" "$WORK/original" trial="$WORK/successor"
```

The inline score adds `cycles.csv`. No raw output archive is necessary.
The reference HUD coverage is made available only to the separate scorer.
As before, only the original RGB stream and phase ledger reach the Zero
executable. Supply `--pack` to a cached run to retain compressed results
for later use. A raw `--retain` selection takes precedence on that case.

`controllers.py` requires all builds to have the same paths, settings,
scorer, reference and per-case input as the earlier capture. The designated
control must also match each earlier Zero image by SHA-256. Each
`NAME=PATH` candidate is compared with that control. The output binds the
controller binaries and image streams to the quality and cycle tables.
The [startup windows](evidence/controllers/station/windows.csv) also
separate frames 0–6, 7–11, 12, 13–15 and 16–23. Deltas are candidate
minus control. See the [engine comparison](CYCLES_RESULTS.md) for the same
frozen controllers on real Cycles passes.

For a later [Cycles](CYCLES.md) controller study, `build.py --zero "$CANDIDATE"`
accepts an existing local `chain_replay` executable in place of `--chain`.
Its manifest records the frozen executable SHA-256 separately. Use a new
bin directory. Pass `--phase-bin` and optionally `--phase-matched` to
`cycles_capture.py run` on every paired build. `run.py` takes the same
switches on direct 24-frame timelines. Recommended primary arms include
the three Zero methods, native AA and the integrated rotated-grid controls.

## Run later on a retained capture

For a retained pan, the following command needs only the CPU diagnostic,
the capture directory and the corresponding verified station cache case.
It accepts original `.rgba` and lossless `.rgba.zst` streams. Use a
turbine case's `reference/` folder in place of the station cache case
for engine captures, or supply raw reference streams.

```sh
env THOR_JOBS=1 python3 -B "$V/phase.py" \
    "$WORK/phase" "$WORK/station-primary/station-pan" \
    "$WORK/station-cache/station-pan" "$WORK/pan-cycles" --matched
```

Use `--candidate "$WORK/successor/station-pan"` for a retained paired
Zero result. Limit to `--arms zero-accum` if only that stream is available.
To include the other Zero arms and native AA, request `--pack-phase` at
Cycles replay time, or `--pack zero-current zero-center native` on a direct
`run.py` invocation. List all desired arms explicitly with `--arms` in
`phase.py`. The compressed streams are expanded into anonymous Linux files
and hashed before use.

## Measurement

Use 24 frames at 30 Hz, with a settled window of frames 12 through 23
and no interval reset inside that window. Start a track at each pixel of
frame 23. Walk backward using output-resolution truth flow, averaging the
motion taps on the same class and instance. Require the nearest sample of
every picture to agree with that identity and stay on screen. Bilinearly
sample the displayed luma error using all four taps. A subpixel boundary
can genuinely mix colors. Report separately whether any positive-weight
tap struck a different surface and whether any tap touched HUD coverage.
Class rows use that class's last-frame area for their denominator. The
other groups use the entire display area. The subsets overlap.

For each track, use luma error `e` in displayed codes and let `q` be four
means, one for each phase across the three cycles. The following powers
are averaged over tracks before taking square roots.

* `ac_rms` removes each track's overall mean and measures the RMS of the
  remaining twelve errors.
* The quarter-rate power is `((q0-q2)² + (q1-q3)²) / 8`. The half-rate
  power is `((q0-q1+q2-q3) / 4)²`. Their square roots give `fps4_rms`
  (7.5 Hz) and `fps2_rms` (15 Hz). Their summed power gives `period4_rms`
  after taking its square root.
* `other_rms` removes each sample's own phase mean. Its power plus the two
  periodic powers must recover the total AC power. `period4_fraction` is
  blank for negligible total variance.
* `lag1_rms` and `lag4_rms` compare adjacent samples and successive visits
  to the same phase. The first uses only complete tracks, so its population
  is narrower than the standard pairwise score.
* `cross_cycle_codes2` first removes each four-sample block mean. It then
  averages the product of corresponding phases over the three distinct
  pairs of blocks. Independent zero-mean noise can have a nonzero apparent
  periodic amplitude in a short sample. Its expected cross product is zero.
  Negative values are possible.
* `recurring_ppm` chooses the phases with the largest and smallest mean
  error on each track. To count, the signed difference for this **same
  pair** must reach 16 luma codes in each of the three cycles.

For the optional matched pass use the full settled clip's precomputed
high-frequency RMS gain. Apply it once to luma detail before tracking and
without clipping. Both raw and matched all-pixel RMSE must reproduce the
existing quality scores within 0.0001 code. No normalized images reach a
viewer or influence the tested programs.

This diagnostic excludes new surfaces and broken tracks, which still matter
in the standard results. It cannot distinguish a periodic source animation
or motion-estimation residual from a genuine phase artifact. A quarter-rate
component alone is not evidence of a particular cause. The paired controls
help identify that cause. Use whole scenes as the independent unit.

## Frozen station findings

On the [fixed-HUD pan](evidence/cycles/station-pan/cycles.csv), 1,347,118
of 2,073,600 endpoint pixels (65.0%) had complete tracks, including 87,292
wire centers. The following values use the rotated grid. The candidate in
the [image audit](evidence/cycles/station-pan/phase.json) is the frozen
controller refit, also checked below.

| Arm | Raw periodic RMS | Matched periodic RMS | Raw recurring ppm | Wire periodic RMS | Wire recurring ppm |
|---|---:|---:|---:|---:|---:|
| Zero control | 3.830 | 4.083 | 17,593 | 11.422 | 116,907 |
| Zero refit | 3.772 | 4.049 | 17,349 | 11.224 | 115,543 |
| Native Linux DLSS SR | 1.189 | 1.253 | 630 | 3.277 | 7,045 |
| FSR 4.1.1 INT8 compatibility | 1.769 | 1.880 | 1,627 | 6.094 | 19,498 |

Across the [six controller replays](evidence/controllers/station/comparison.json)
the registration experiment `r6` changed just the pan. The 404-parameter
`refit` improved [PSNR, pairwise flicker and severe pixels](evidence/controllers/station/quality.csv)
on all six. Its mean changes were +0.028 dB, −0.072 codes and −92 ppm.
Aligned detail fell 0.007 on average, also falling on every path.

The [cycle table](evidence/controllers/station/cycles.csv) shows that mean
periodic RMS fell from 2.955 to 2.932 and from 3.114 to 3.105 after contrast
matching. All five moving paths improved, with a small regression at rest.
On wires the refit increased recurring swings by 147 ppm raw and 557 ppm
matched on average. Braking was particularly sensitive, increasing by
2,379 and 3,517 ppm. Mean temporal improvement can therefore coexist with a
more persistent local failure. Keep the wire brake and still path separate
when evaluating the next change.
