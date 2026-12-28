# Matched dispatch timing

Use the same frozen input, reference and numerical receipt as the blind
review. The [local workflow](README.md) defines the variables. Choose
a new output directory. Omit `--energy-index` to skip all counter access.

```sh
env THOR_JOBS=1 python3 -B "$L/timing.py" \
    "$WORK/input" "$WORK/replay" "$WORK/receipt.json" "$BIN" \
    "$DLSS" "$FSR" "$WORK/dispatch" --energy-index 0
```

One run starts 16 fresh processes, each with its own offline namespace,
empty temporal history and the same sequence of RGSS pictures. Each of
the four reconstructions appears once in each position. Each ordered
pair of different reconstructions occurs once as neighbors within a round.
The script rechecks every executable, provider library and input. The
same verified reference must have at least two identical replays. Each
new output must match the original stream exactly, including alpha. A
different camera, motion setting, model, verdict or lock trace fails the
experiment. Only the new verified duplicate is removed.

## What the clocks include

* In [chain_replay.c](https://github.com/daniel-h-0/zerofg-neuron-plus/blob/main/integration/droiddeck-dev/zerosr/temporal_bench/chain_replay.c)
  the Vulkan `ALL_COMMANDS` interval brackets `vkp_effects_run`. It starts
  after the RGBA upload command and ends before transfer to the readback
  and phase vote buffers. Spatial runs use the same color with temporal
  reconstruction disabled.
* In [replay.cpp](../replay.cpp) the `BOTTOM_OF_PIPE` interval brackets
  provider evaluation. It starts after uploading color, depth, motion
  and the provider's other inputs, converting color to the worker's
  working format and preparing the output. It ends before converting
  the result to display RGBA and before downloading it. Provider-internal
  passes count. External format conversion and producing the engine's
  extra buffers are outside this interval.
* The GPU figure measures the work between those two commands, subject
  to pipeline overlap, scheduling, clock variation and other GPU clients.
  It excludes CPU setup, compilation outside the bracket, the rest of
  rendering, display and scanout. The two programs have different
  resource contracts and pipeline stages. No subtraction estimates
  the cost of adding a provider to a game.
* `worker_validation_ns` is elapsed host time for the whole replay and
  output check. It includes startup, load, transfers and readback. The
  [counter window](../METER.md) spans all 16 runs, checks and inter-run
  gaps. It also includes other software on the GPU and CPUs. Detailed
  per-process window endpoints stay in the private `endpoints.json`.
  The optional GPU meter requires a single NVML device, the same name
  as both provider traces, and the same GPU selected in the capture.
  Only the NVIDIA ICD and device 0 are exposed to each worker.

Late summaries use indices 8 through the last frame, require temporal
Zero to be locked on each one and preserve every timed sample including
outliers. P95 uses nearest rank. Round medians show variation within
the recorded run. These repeated pictures are
correlated, so the summary gives no independent-sample confidence bound.

## Pilot, 27 December 2026

The [timing record](../evidence/longshot/timing.json) binds all 384
frame durations to the [original pilot](PILOT.md). The test used a
GeForce RTX 3080 Laptop GPU with driver 620.85.02. Each row covers 64
late samples at 768×432 to 1152×648, four repeats of frames 8–23.
**All 16 outputs matched their original byte for byte.**

| Replay | Median ms | P95 ms | Max ms | Round medians ms |
|---|---:|---:|---:|---|
| Spatial Zero | 0.437 | 0.446 | 0.464 | 0.439, 0.434, 0.435, 0.437 |
| Temporal Zero | 0.680 | 0.690 | 0.707 | 0.680, 0.680, 0.680, 0.684 |
| Native Linux DLSS SR | 0.605 | 0.615 | 3.069 | 0.607, 0.602, 0.606, 0.605 |
| FSR 4.1.1 INT8 compatibility port | 1.316 | 3.420 | 4.160 | 1.442, 1.086, 1.082, 2.379 |

The host was shared. All 32 endpoints reported graphics and compute
clients, with utilization spanning 2–89% and graphics clocks 1920–1935 MHz.
The compatibility port's inter-round spread and DLSS's maximum exceed
what a median alone would suggest. The timings cannot distinguish
content cost from contention or provider scheduling.

During the full 61.504 s window the GPU used 4,879.1 J (79.3 W mean)
and the measured CPU package used 3,946.5 J (64.2 W mean). No provider
wattage, per-frame energy, frame rate, display latency or handheld
power estimate follows from these shared totals.

Endpoint client counts in the record are `[present, unavailable]`.
The original endpoint file remains private. Recheck its identity against
`shared.endpoints_sha256` in the record when auditing the local run.

Run this check on the private pilot logs without opening any GPU device.
Set `LOGS` to the completed timing directory. The function compares
every timestamp in the original worker logs, the timing summary and
the shared counter intervals.

```sh
PYTHONPATH="$L" python3 -B - "$LOGS" "$L/../evidence/longshot/timing.json" <<'PY'
from pathlib import Path
import sys
from timing import audit
audit(*(Path(p).resolve() for p in sys.argv[1:]))
PY
```

## Compare a qualified candidate

For a sustained workload with idle controls and batched GPU queries see
the [resident pilot](RESIDENT.md). This section uses the usual single-clip
workers for archived control and drift checks.
The [quiet-device check](RESIDENT_RESULTS.md) failed on this laptop.
Use the dispatch measurements and set aside energy comparisons.

Use [pilot_meter.py](pilot_meter.py) to include the public trial and
the corrected [adapters](../VALIDATION.md). It opens only the public
pilot, its original replay and witness. Use the paths from
[qualification](../QUALIFY.md). PAIR is the trial worker directory.
Choose BASE as either the original pilot's fixed worker directory
or the same trial sources built without post-motion. In the latter
case, preflight checks the recorded compiler, source and SDK digests
and all non-Zero tools. Execution also checks the mode markers.

Start with the CPU-only check. Use run in a coordinated timing window,
after inspecting other GPU clients. Use a new private METER directory.
The last command verifies the completed logs and counter data against
the printed index digest without accessing the GPU.

~~~sh
env THOR_JOBS=1 python3 -B "$L/pilot_meter.py" check \
    "$ROOT/longshot" "$OUT" "$PAIR" "$BASE" "$CONTROL" "$DLSS" "$FSR" --receipt "$RECEIPT"

env THOR_JOBS=1 python3 -B "$L/pilot_meter.py" run \
    "$ROOT/longshot" "$OUT" "$PAIR" "$BASE" "$CONTROL" "$DLSS" "$FSR" "$METER" --receipt "$RECEIPT"

env THOR_JOBS=1 python3 -B "$L/pilot_meter.py" verify \
    "$METER" --index "$INDEX"
~~~

One preliminary replay per arm rechecks the expected stream and
establishes the disabled control's first output when requested.
Then four balanced rounds start fresh, isolated processes. All
worker runs must preserve settings, pixels and controller traces.
A changed vendor stream stops the run and leaves its private image
and difference counts. The trial must reproduce its recorded number
of enhanced source frames. The index includes each control's locks
and delivery, measurement windows 0–6 and 12–23, paired round ratios,
clock checks and shared counter totals. Only the older pilot timing
above pools frames 8–23.

The per-worker host clock here brackets the isolated launch and
collection of its logs. The shared interval also includes validation,
hash checks and gaps. Neither measures an application's full frame.
In the published pilot, summing all 384 GPU dispatch durations yields
0.33634 s in 61.50393 s of counters (0.55%). In the [station placement
record](../evidence/placement/timing.json) it is 1.97144 s in 39.63151 s
(4.97%). These fractions describe coverage of the counter interval by
the timestamps. Quantifying shader energy requires a different workload.
