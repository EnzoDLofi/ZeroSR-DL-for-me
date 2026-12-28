# Dispatch time and shared energy

There are three clocks in the host experiment. A game, display and clean
power domain are still required to measure the user's actual experience.
Keep these results separate from handheld thermal, battery and scanout tests.
The [private game pilot](longshot/TIMING.md) exercises all three clocks
in a balanced four-arm schedule over the same verified input.
The [candidate procedure](longshot/TIMING.md#compare-a-qualified-candidate)
can use a same-source disabled control or the exact historical binary.
The [resident pilot](longshot/RESIDENT.md) brackets repeated work separately
from initialization, final output reads and idle power.

**The laptop's NVML energy check failed.** On 27 December 2026 with
driver 620.85.02, two telemetry signals disagreed by a factor of 7.5 at
sustained 0% GPU utilization. Treat energy-derived values from this
configuration as unvalidated diagnostics, including earlier records.
See the [idle control and timing results](longshot/RESIDENT_RESULTS.md).

* **GPU timestamps** in the score tables bracket Vulkan work for one image.
  The provider adapter uploads inputs before the measured dispatch and
  reads the result back afterward. The Zero chain uses its own compositor
  boundaries. Queue scheduling and competing work can affect both.
  Consult the [Vulkan timestamp sample](https://docs.vulkan.org/samples/latest/samples/api/timestamp_queries/README.html)
  for units and pipeline stages.
* **Replay and validation time** starts immediately before the fresh process
  and its runner checks and ends when that process and output validation
  have completed. This includes initialization, transfers, disk I/O, GPU
  work and output checks. It excludes rendering and the final comparison
  against retained RGB. Dividing by frames would conflate startup and
  steady-state costs.
* **Shared energy** is a counter difference over the entire process
  interval, including validation. It includes all work on that GPU and,
  where readable, all work on the CPU package. It cannot identify process
  consumption or establish battery drain. Use the actual meter interval in
  seconds for average power. Each sample records the duration of the
  counter reads and uses their monotonic midpoint.

## Run

Select a complete retained pan with all three method outputs and use the
same executable directory, inputs and provider libraries. Set
`--energy-index` to the NVML index of the GPU. The model must match both
integrated reports. On multi-card machines with duplicate model names the
caller must verify the chosen card separately. The Zero replay executable
does not identify its physical device. Use the same device-selection
environment for all processes. The output always marks `attributed=false`.

```sh
env THOR_JOBS=1 python3 -B "$V/repeat.py" \
    "$WORK/station-bin" "$WORK/station-primary/station-pan" "$WORK/pan-meter" \
    --dlss "$DLSS" --fsr4 "$FSR" --repeats 3 --energy-index 0
```

For [Cycles](CYCLES.md) provide the matching turbine run instead of the
station capture and add `--cycles "$WORK/cycles-cache/turbine-pan"`.
The runner does not install libraries, change clocks, modify permissions,
stop other clients or ask the operating system for exclusive access.

`shared_energy.json` contains run order, dispatch times, selected model and
driver, counter readings, output SHA-256 identities, active graphics/compute
client indicators, clock rates and utilization snapshots. It never stores
process identifiers or command lines. Graphics and compute indicators
sampled before and after the replay can reveal contention. Empty snapshots
cannot prove an isolated run. The runner rotates the order over groups of
three repeats so each arm occupies each position once. `repeats.csv`
contains the full-image comparison. Omitting `--energy-index` preserves
the original repeat order and does not load NVML.

GPU energy uses the millijoule counter from
[NVML](https://docs.nvidia.com/deploy/nvml-api/620/api/group__nvmlDeviceQueries.html).
CPU data use the readable top-level Intel package counters from the
[Linux powercap interface](https://docs.kernel.org/power/powercap/powercap.html)
in microjoules, excluding subdomains to avoid double counting. The reader
rejects a decreasing GPU counter and an ambiguous CPU decrease. It handles
one CPU wrap near the reported range endpoint. Keep these intervals short.
Long measurements may span multiple wraps. Unavailable package readings
remain empty. Unsupported GPU counters fail an explicitly requested energy run.

For attributable measurements, use an isolated graphics device, confirm all
clients and frequency policies, warm each pipeline to thermal equilibrium,
balance method order and repeat at equal delivered cadence. Record an
external or isolated baseline under the same display workload. Add game
event timestamps and optical or compositor presentation witnesses for
latency. A timestamp difference at dispatch alone cannot answer when the
player sees the result.
