# Reproduce one public candidate comparison

Use [qualify.py](qualify.py) for a new fixed and indexed host worker.
The run uses a published station pan, the Blender Cycles cache, the
owner's development game pilot, continuous resize controls, label
probes and a balanced repeat. The only game paths it opens are
`pilot`, `replay-pilot` and `pilot-witness.json` under the private
longshot archive. All outputs stay on the local machine.

## Inputs

* ROOT is the original local development archive. It contains the
  Cycles camera cache under `cycles-v2`, the verified RGBA repeats in
  `station-redraw/station-pan` and the private pilot under `longshot`.
* CONTROL and TRANSITIONS are the original corrected adapter bin
  directory and five complete reports used for the
  [continuous-size study](TRANSITIONS.md). The launcher checks every
  report hash and build. DLSS is the same Linux NGX runtime and FSR
  is the pinned Vulkan INT8 compatibility library. Review the
  [ordinary GPU setup](README.md#setup). The balanced counter test
  needs the same NVIDIA device and readable NVML counters.
* ZERO_ROOT is the trusted candidate source directory. It must contain
  the matching compositor headers, NPU protocol and replay scripts.
  For the extended image ledger, include `layer/jitter_shm.h` from that
  same revision. Both replay modes record its digest when present.
  Leave old three-directory exports intact to reproduce their receipts.
  CPP is the corresponding patched DroidDeck native tree. Use a fresh
  OUT directory on an owner-controlled volume under the local home.
  Set TMPDIR separately for scratch files. Leave at least 3 GiB of
  scratch space plus 1.5 GiB on the output volume.

## Run

Check the laptop's current GPU clients with `nvidia-smi`. Use the
workspace slot allocator once for the entire sequence. Keep the shell
log outside OUT. The command below requests a temporal post-motion
comparison. It sets `ZERO_POST_MOTION=1` on the build process, so
the source tree's own build script selects the C definition. The same
fixed executable then runs for every matched case including the pilot.

```sh
V=comparison/pc_match
env THOR_JOBS=1 python3 -Bu "$V/qualify.py" \
    "$ROOT" "$CONTROL" "$TRANSITIONS" "$OUT" \
    --sr-source "$ZERO_ROOT" --chain "$CPP" --post-motion \
    --dlss "$DLSS" --fsr4 "$FSR"
```

Replace `--sr-source … --chain …` with `--bin "$PAIR"` for an existing
verified pair built with `--station --transitions --phase`. Keep
`--post-motion` on when that executable has the comparison default.
Omit it for the ordinary replay configuration. Use `--expect "$SHA256"`
to pin the expected fixed worker. Add `--all` to expand the station
and startup stages to the complete 20-case station collection.
The quick path uses four upstream controls and three matched startup
scenarios with six deliberate label mismatches. Every run includes
the complete engine, pilot and size stages. On a busy machine, replace
`--dlss … --fsr4 …` with `--no-timing`. This reads the archived vendor
scores without launching either runtime or the balanced meter. It marks
both cost and drift as unavailable. The trial replays still use the GPU.

### Measuring the same worker later

If only a short GPU window is available, keep the verified `--no-timing`
run intact. Bind a new four-way meter to its existing images. Use the
same `--post-motion` setting as the build. Keep both output directories
as siblings so the new files cannot change the qualification receipt.

```sh
env THOR_JOBS=1 python3 -Bu "$V/paired_meter.py" \
    "$CONTROL" "$OUT/worker" "$OUT/station/report.json" "$METER" \
    --dlss "$DLSS" --fsr4 "$FSR4" --post-motion --energy-index 0 \
    --measure-drift "$ROOT/station-redraw/station-pan"
sha256sum "$METER/timing.json"
python3 -B "$V/attach_meter.py" "$OUT" "$RECEIPT" "$METER" "$METER_SHA"
```

Use the original printed qualification digest for RECEIPT and the new
timing digest for METER_SHA. The check replays the numeric audit, binds
the provider versions, adapters, workers, controller output and station
report, and checks the recorded motion count in each repeat. It leaves
the original timing field empty. The device counters span all four
workers, host validation and any other clients sharing the device.

## Checking changes to the spatial filter

By default, both spatial outputs must match the original archive.
Select `--gradient-control` for the smooth gradient fix. With that
switch, both outputs must match the independent
[gradient control](evidence/gradient-control.json) exactly on every
selected station case and all three Cycles clips. The saved comparisons
keep the original Zero, DLSS and FSR results and add three
`gradient-zero-*` arms. Compare against `gradient-zero-accum` to measure
the temporal change separately from any change in spatial filtering.

The historical gradient control used internal revision `8018a907` with post motion off. For a new control set `SOURCE` to a separate runtime checkout and keep its results separate unless the hashes match. Use the same Vulkan driver as the candidate. Keep the control
directory separate from the candidate output.

```bash
export ZERO_POST_MOTION=0
python3 build.py "$RESULT/worker" --chain "$CHAIN" --sr-source "$SOURCE" \
    --station --transitions --phase
python3 cycles_capture.py run "$RESULT/worker" "$ROOT/cycles-v2" "$RESULT/engine" \
    --previous evidence/turbine/provenance.json --phase-bin "$RESULT/worker"
python3 path_check.py "$RESULT/worker" "$RESULT/station" --all
python3 gradient_control.py "$RESULT" "$RESULT/gradient-control.json"
cmp "$RESULT/gradient-control.json" evidence/gradient-control.json
```

Use `--precision-control` for the later detail and clamping changes.
Compare to `precision-zero-accum` to isolate the motion pass. The two
spatial arms must match the [independent capture](evidence/precision-control.json)
on the same images. The report also keeps the original and gradient
comparisons. An earlier receipt keeps its original controls when rechecked.

To reproduce this control, export `6a5cd434`, repeat the build above
with motion off in a fresh directory, and run the following commands.

```bash
python3 cycles_capture.py run "$RESULT/worker" "$ROOT/cycles-v2" "$RESULT/engine" \
    --previous evidence/turbine/provenance.json --phase-bin "$RESULT/worker" --phase-matched
python3 path_check.py "$RESULT/worker" "$RESULT/station" --all
python3 gradient_control.py "$RESULT" "$RESULT/precision-control.json" --control precision
cmp "$RESULT/precision-control.json" evidence/precision-control.json
```

### Checking the continuous resize profile

The standard DRS run supplies a shifted sample on every present. For
the continuous GPU profile with no generation, repeat it with the
[layer's centering rule](https://github.com/daniel-h-0/zerofg-neuron-plus/blob/main/integration/droiddeck-dev/zerosr/SETTINGS.md).

```sh
env THOR_JOBS=1 python3 -Bu "$V/resize_policy.py" \
    "$OUT" "$RECEIPT" "$CHECK_RESIZE"
```

The study uses the same 48 positions from each verified walk. It
regenerates the centered and shifted renders for each size. It selects
exactly one of their frames at the original time and checks its hash.
A centered frame has a zero offset and an inactive ledger slot. The
phase counter continues advancing. Only the selected colors and offsets
reach the indexed worker. The original qualification supplies both
controls. The reference is the same 256-sample image at each timestamp.

The model assumes a successful present per source, a swapchain resize
for each change of input geometry, and SPIR-V jitter with RGSS4. A game
can change its internal render size while keeping the swapchain fixed.
Keep the ordinary all-shifted results for that case. Neither replay
measures the cost of a game rebuilding its swapchain.

## Reading the result

The final line gives a SHA-256 for verification.json. Save it with the
fixed worker identity before changing any source. Keep all measurements
and stderr logs. Verification checks the local records without relaunching
the game, renderer or workers.

```sh
python3 -B "$V/qualification_report.py" "$OUT" --verify "$RECEIPT"
```

* **Delivery and reliability.** The run requires byte-identical
  fixed and indexed outputs and matching vote and lock histories.
  Current-only and centered controls must reproduce their archived
  bytes. An enhanced temporal job must acknowledge both the selected
  mode and number of enhanced sources. On spatial controls a configured
  worker may omit both markers or report exactly zero enhanced sources.
  See coverage.csv. Zero delivered sources is an
  observed outcome on some schedules. No enhanced delivery across all
  station jobs fails an enhanced comparison.
* **Fidelity.** The renderer, per-pixel truth, input and cycle hashes
  must match. Deltas in deltas.csv are trial minus the named comparison.
  Read the worse column for every unfavorable direction, including
  severe pixels and matched contrast. An empty cell does not establish
  equivalence. Several views of the same scene are correlated.
* **Game behavior.** The pilot uses genuine game data. Its late
  motion residuals, threshold crossings and gradient under two
  contrast targets are in checks.json and pilot/split.json. It lacks
  independent truth. Inspect the raw and matched measurements together
  to distinguish stability from loss of contrast.
* **Label failures.** The probe intentionally supplies an active
  RGSS ledger for a centered or one-phase-late picture. Inspect
  probes/quality.csv and coverage.csv for changes while labels are
  unreliable. The guarded preview toggle is a separate diagnostic from
  the primary post-motion mode.
* **Cost.** Four balanced rounds must finish with the same controller
  outputs and locks. Any vendor drift is counted pixel by pixel.
  The report keeps probe and late dispatch statistics and explicit
  shared-energy totals. See [the counter boundaries](METER.md).
  Desktop traffic and compute jobs can contaminate all timing samples.
  No isolated energy, end-to-end latency, performance on the handheld
  or stock Radeon result follows from this run.

Completion confirms the comparison passed integrity checks. Review
regressions against both the earlier Zero output and integrated
providers before considering a release. Keep the
[sealed evaluation](longshot/HOLDOUT.md) separate.
Its optional [nomination check](longshot/HOLDOUT.md#nominate-a-publicly-checked-worker)
binds this exact public receipt and delivery mode to the final list
before a reserved take runs.

## Inspect motion, held objects and uncertainty

Use [crosscheck.py](crosscheck.py) after verifying the public receipt.
Set CHECK to a fresh directory outside OUT. Leave 3 GiB of temporary
space for the single active 1080p world. One CPU worker replays small
GPU jobs in series. The archived render executable, textures, vendor
controls and the trial’s exact fixed executable stay pinned. No vendor
runtime or power counter is launched by this command.

The held-object scenes use the same spatial-control selection as the
station and Cycles reports. An original trial must still match the
original spatial images. A gradient or precision trial must match
both corresponding image hashes on all six paths. The temporal and
vendor columns still use the archived baseline. The [second set of
spatial hashes](evidence/world/spatial.json) can be reconstructed
with the two control workers above. Use separate fresh destinations.

```sh
env THOR_JOBS=1 python3 -Bu "$V/world_spatial.py" \
    run "$ROOT" "$GRADIENT_WORKER" "$WORK/world-gradient"
env THOR_JOBS=1 python3 -Bu "$V/world_spatial.py" \
    run "$ROOT" "$PRECISION_WORKER" "$WORK/world-precision"
python3 -B "$V/world_spatial.py" seal "$WORK/world-gradient" "$WORK/world-precision" \
    "$WORK/world-spatial.json"
cmp "$WORK/world-spatial.json" "$V/evidence/world/spatial.json"
```

Then run the comparison with the candidate and its original receipt.

```sh
env THOR_JOBS=1 python3 -Bu "$V/crosscheck.py" \
    "$ROOT" "$OUT" "$CHECK" --receipt "$RECEIPT"
```

* Add `--bin "$PAIR"` when OUT used an external binary pair. Add
  `--peer "$OTHER_OUT" "$OTHER_RECEIPT"` for two qualified trials.
  Use `--peer-bin "$OTHER_PAIR"` for an external peer. Both workers
  then replay the pilot and all three Cycles shots against one shared
  set of gradient targets. Each must reproduce its original pixels in
  all four scenes. The held-object run is for the primary trial. Use
  `--skip-world` to repeat only the contrast checks.
* Add `--tails` to count [joint severe events](longshot/TAILS.md).
  Add `--field` to also capture the trial's existing motion readback
  during a separate isolated replay. This requires identical output
  pixels and lock counts with readback on and off. Its reference is
  recorded low-resolution motion in the pilot and high-resolution
  motion in Cycles. The analysis never sends either signal to Zero.
* The six [original 3D paths](RESULTS.md) have an item attached to the
  camera. The Cycles class with the same number is a moving carriage.
  Station contains no such class. Keep these distinct. The 3D world
  uses the original archived renderer and metric. The shifted and
  centered spatial controls must reproduce the archived pixels.
  The legacy vendor controls in this world are retained as measured,
  without retroactively changing their context arguments.
* Read `bounds/classes.csv` for the probe (frames 0–6), onset (7–11),
  settled window (12–23), and its three four-frame parts. Paired
  patches of the same image and partial windows are dependent.
  `bounds/world.csv` keeps each mean, every per-camera difference,
  leave-one-camera-out range and 2.5/97.5 percentiles over the 46,656
  ways of drawing six entire paired paths with replacement. The
  resampling describes these reused scenes. It cannot estimate how a
  different game or human observer will rate the result.
* `bounds/rows.csv` gives the motion residual, phase and severe tails.
  `bounds/edges.csv` counts same-pixel severe transitions on the
  pilot and the three Cycles shots. The `old` column is always the
  original Zero. Inspect raw images, split calibration and same-window
  matching separately. An unmatched target stays unavailable. The
  minimum changes if an added trial has a lower gradient. Compare two
  such trials by passing both into the same analysis.
* `edge-8` means a current contrast step of at least 16 luma codes
  to a cardinal neighbor in the shared centered control, plus eight
  valid prior projection steps. It does not require that an edge was
  present throughout those eight steps. `edge-short` has one to seven
  valid steps. The fast subset starts at five output pixels per frame.
  The boundary subset has at least a 1.05 depth ratio or a flow jump
  of one output pixel per frame in a 3×3 source neighborhood. The
  [same geometry check](longshot/ENGINE.md) also supplies
  `bounds/footprints.csv` with identity changes and mixed donors.
  On the pilot, the measured quantity is display disagreement. On
  Cycles, it is change of error against supersampled renderer truth.
* `bounds/bounds.json` keeps the candidate and source receipts,
  table hashes and, if available, four ratios of paired round
  medians. Check the range, each leave-one-round-out median and
  the subset with identical GPU clock readings before and after
  both processes. A matched endpoint does not prove a stable clock
  throughout a run. Four potentially dependent blocks cannot support
  a precise 95% estimate. Even an ideal independent four-block sign
  test has a smallest possible two-sided p-value of 0.125.
* The CPU-only [table reduction](temporal_bounds.py) can be run
  separately using `"$ROOT" "$OUT" "$FRESH" --receipt "$RECEIPT"
  --world "$CHECK/world" --suite "$CHECK/suite.json"
  --tails "$CHECK/tails"`. Omit any
  optional study when unavailable. The printed digest identifies
  `bounds.json`. Store it with the corresponding public receipt.
