# Repeated game pilot on a resident GPU

Use this desktop-only experiment to investigate work inside the dispatch
and submit loop. The [ordinary pilot](TIMING.md#compare-a-qualified-candidate)
remains the reference. This experiment neither starts a game nor accesses the
reserved takes. It needs the previously qualified public comparison, exact
source for its post-motion worker, and the corresponding disabled build.
See the [PM04 replay and failed energy control](RESIDENT_RESULTS.md)
for the December 2026 run on the NVIDIA laptop.

## What repeats

The public input has 24 frames, 768×432 to 1152×648, 60 Hz nominal, four
RGSS phases. Each arm starts with an empty temporal history every 24
inputs. Pipelines, descriptors, GPU input images and output targets survive
across clips. The first pass calibrates, then come the requested warm passes,
the measured passes and one final check. This stresses repeated startup,
lock and reconstruction. It cannot establish indefinite history stability.

* Zero reads the RGBA8 input and jitter ledger. Private build changes replace
  the replay file exchange with an in-memory ledger on the same simulated
  17 ms timeline. The full effects chain still runs with the detector,
  source retirement and normal history updates every frame. The ordinary
  verifier consumes GPU-to-CPU 240×135 crops when requested. No engine
  depth, motion, reference image or alternate worker is mounted for Zero.
* Optional **shadow** mode suppresses those crop copies only during warm and
  busy phases. It supplies the same CPU detector with the corresponding
  calibrated prior crop. The calibration and final passes make real copies
  and must agree byte for byte for each consumed crop. Each clip checks
  detector decisions, rotation, votes, lock and enhanced-source counts.
  This mode tests the readback cost on an identical repeating clip. It would need
  information unavailable to the live application.
* Native Linux DLSS and FSR4-VK receive the same color input converted as in
  the original adapters, plus the captured depth, motion and camera, exposure
  one, no reactive mask. Each receives a reset on frame zero. Extensive
  per-dispatch FSR logging is disabled. Check the pinned runtime hash, model
  selection, exact shader profile and original 4.1.1 INT8 source in addition
  to every output hash. This is the NVIDIA Vulkan compatibility path. Stock
  Radeon behavior remains unmeasured.
* A fence retires each submitted frame. All GPU timestamps and three
  full-clip snapshots are collected after the busy interval. One snapshot
  of the last measured pass copies to device-local storage inside the busy
  wall interval, outside the dispatch timestamps. There is no host image
  output, timestamp fetch or next-frame input upload inside that interval.
  Every snapshot must match its own conventional arm. Intermediate
  outputs in the other passes are not read.

## Build and check without the discrete GPU

Use private mode-0700 local directories and direct absolute paths under the
local home. Use fresh subdirectories for each output. The sources and private
build details are in [qualification](../QUALIFY.md) and the [pilot timing
instructions](TIMING.md#compare-a-qualified-candidate). ZERO_ROOT contains
compositor, temporal_bench and npu_sr. NGX contains the Linux SDK include
directory and static library. FFX contains the matching FidelityFX headers.
VALIDATOR contains the usual lib and share directories of a compatible
Khronos validation layer. No SDK, model, worker or game data goes in Git.

~~~bash
L=comparison/pc_match/longshot
slot=(env THOR_JOBS=1 nice -n 8 python3 -Bu)
gpu=(env THOR_JOBS=1 nice -n 8 python3 -Bu)
inputs=("$ROOT/longshot" "$OUT" "$PAIR" "$BASE" "$CONTROL" "$DLSS" "$FSR")

"${slot[@]}" "$L/resident_build.py" "$ZERO_ROOT" "$CPP" "$PAIR" "$BASE" "$PRIVATE/cpu" --cpu-test
"${slot[@]}" "$L/resident_smoke.py" "$PRIVATE/cpu" "$PAIR" "$BASE" "$PRIVATE/smoke" \
    --validator "$VALIDATOR"
"${slot[@]}" "$L/resident_build.py" "$ZERO_ROOT" "$CPP" "$PAIR" "$BASE" "$PRIVATE/probe" \
    --ngx "$NGX" --ffx "$FFX"
~~~

The synthetic Vulkan test uses lavapipe with no GPU device mounted. Its
stand-in provider checks only the timing, image and control plumbing.
The builds reproduce the uninstrumented Zero binaries first. The second
build also reproduces the archived provider adapters. Keep the second
printed SHA-256 digest as BUILD. Set RECEIPT to the SHA-256 digest from
the public qualification.

For another candidate, rebuild both ordinary arms from its exact sources,
rerun the public qualification and prepare new probes. Source, image,
runtime or controller changes invalidate earlier validation. Use only
the uninstrumented worker for [nomination and sealed scoring](HOLDOUT.md).
Reserve the extra shadow and telemetry runs for investigations of cost.
They produce no independent quality score.

~~~bash
args=("${inputs[@]}" "$PRIVATE/probe" --receipt "$RECEIPT" --build "$BUILD")
"${slot[@]}" "$L/resident.py" check "${args[@]}"
~~~

## Coordinated GPU window

Inspect current users and activity before starting. The idle monitor
requires nine samples over at least 1.9 seconds with median GPU utilization
at most 5%, peak at most 15% and stable graphics and compute counts where
available. It retries for up to 25 seconds before deferring. It runs at
startup and again before each measured worker. Quiet samples do not
guarantee exclusivity. There are no power limit or clock writes.

~~~bash
"${slot[@]}" "$L/resident.py" idle
"${gpu[@]}" "$L/resident.py" validate "${args[@]}" "$PRIVATE/validation" \
    --validator "$VALIDATOR"
~~~

Validation runs the ordinary disabled worker and six private replays,
covering both verifier modes under Vulkan synchronization validation.
It checks each stream against its reference. It fails on validation errors,
unconfirmed layers, device changes or altered controller schedules. Keep the
printed digest as VALIDATED. Timing uses fresh processes without the layer.
Use a separate path for an optional second experiment with --shadow.

~~~bash
"${gpu[@]}" "$L/resident.py" run "${args[@]}" "$PRIVATE/timed" \
    --validation "$PRIVATE/validation" --validated "$VALIDATED" --warm 64 --cycles 256 --idle 2
~~~

Keep the final digest as INDEX. Both checks below are CPU-only.

~~~bash
"${slot[@]}" "$L/resident.py" verify "$PRIVATE/timed" --index "$INDEX"
"${slot[@]}" "$L/resident_report.py" "$PRIVATE/timed" --index "$INDEX" >"$PRIVATE/report.json"
~~~

## Interpreting the logs

Four counterbalanced blocks give four observations per arm. Paired ratios
divide trial by each control within each block. Review the four ratios,
their range and leave-one-block-out medians. The repeated inputs are not
independent scenes. The probe window covers frames 0 through 6, the late
window 12 through 23. Review the first and last measured quarters and p95
alongside medians.

GPU timestamps run bottom-of-pipe to bottom-of-pipe around the dispatch.
They exclude staging, snapshot conversion and readback. The worker clock
includes serialized submission, effects, verifier, fences and the final
device-local snapshot. Neither clock covers scene rendering, input,
presentation or scanout. Check dispatch occupancy and the fraction of
the busy counter bracket covered by the worker timer.

Each power window also has an interior estimate using only samples at
least 500 ms from both ends. Fewer than three remaining samples leave that
estimate empty. Differences from the full windows show sensitivity to
boundary changes, including clock and counter lag. This check makes no
assumption that the meters respond within 500 ms.

Shared NVML and available CPU package counters are sampled before warmup,
during warmup, around busy work and during the subsequent idle interval
while the worker still owns its allocations. The report includes bracket
duration, utilization, client counts, GPU frequency, temperature, CPU load
and the submitting logical CPU's load. Check for client changes and wide
clock ranges. Load on this laptop can change both CPU scheduling and GPU
power limits. The two above-idle calculations subtract preceding or following
idle watts from busy watts before scaling to the number of inputs. Preserve
negative deltas. The counters measure the shared domains, with no per-process
attribution, system wall draw, mobile energy or battery conclusion.

## Cross-check the counter

Optional read-only telemetry records the driver's reported power in
milliwatts and cumulative energy in millijoules about four times per second.
It samples the same GPU independently of the worker harness. Both readings
come from the same driver. They can respond on different timescales.

In a second shell before starting the measured workers, use a fresh log and
the same future output directory as the run. Give the end of the coordinated
GPU window as an ISO timestamp with a timezone, at most 15 minutes ahead.
The reader stops when the experiment's index appears or the deadline arrives.
Wait for the startup message before starting the run. Preserve both printed
digests and use them for the offline comparison.

~~~bash
"${slot[@]}" "$L/power_trace.py" "$PRIVATE/power.jsonl" "$PRIVATE/timed" --until "$UNTIL"
"${slot[@]}" "$L/power_report.py" "$PRIVATE/timed" "$PRIVATE/power.jsonl" \
    --index "$INDEX" --meter "$METER" >"$PRIVATE/power-report.json"
~~~

The report integrates linearly interpolated reported power between worker
counter boundaries. It also estimates cumulative energy at those same
boundaries and compares that estimate to the original counter difference.
Large disagreement, especially over the idle intervals, undermines an
estimate of incremental power. Retain the signals separately.

After all workers exit, a separate quiet control checks both telemetry
signals over roughly 12 seconds of low utilization. Every rolling group
of nine samples must still pass the activity gate. The first command
requires GPU access. The second verifies the private record offline.

~~~bash
"${slot[@]}" "$L/power_idle.py" "$PRIVATE/idle.json"
"${slot[@]}" "$L/power_idle.py" "$PRIVATE/idle.json" --verify "$IDLE"
~~~
