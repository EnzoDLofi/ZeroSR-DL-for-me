# PM04 on the public game pilot, 27 December 2026

**PM04 cost about 157 µs more per late dispatch than PM05 with the
feature disabled.** The first seven frames cost roughly the same. Both
Zero modes locked on 17 of the 24 inputs. PM04 used post-motion on 14.
The GPU energy control failed. Keep the timing results separate from
the energy readings.

## Timing

One NVIDIA GeForce RTX 3080 Laptop GPU, driver 620.85.02. The [public
pilot](PILOT.md) repeats 768×432 to 1152×648 with four jitter phases.
The [resident procedure](RESIDENT.md) used 64 warm passes and 256 measured
passes in each of four balanced rounds, giving 24,576 measured inputs per
arm. Each pass resets the temporal history. The [production verifier
results](../evidence/resident/production.json) retain the ordinary crop
transfers, detector and history updates, using the instrumented replay.
Both Zero arms consumed 16 previous crops per clip.

All times below are µs. Probe covers frames 0–6 and late covers frames
12–23. Each column shows the median across the four rounds, except peak,
which is the maximum over all rounds. Worker time divides the entire
measured clip loop, including serial submissions, fence waits and one
device-local snapshot pass, by the number of inputs.

| Arm | Probe median | Late median | Late p95 | Late peak | Worker per input |
|---|---:|---:|---:|---:|---:|
| PM05 disabled | 447 | 681 | 692 | 721 | 887 |
| PM04 enabled | 448 | 838 | 851 | 880 | 1,012 |
| Linux DLSS SR Quality | 656 | 656 | 669 | 701 | 826 |
| FSR4-VK 4.1.1 INT8 | 1,188 | 1,186 | 1,207 | 1,376 | 1,450 |

PM04's median paired late dispatch ratio was **1.230×** PM05
(range 1.227–1.234), **1.275×** DLSS (1.266–1.282) and **0.707×**
FSR4-VK (0.701–0.708). The PM04 late median in the first and last
quarters was 838.1 and 838.7 µs respectively. The four blocks support
repeatability on this clip. They do not provide four independent scenes.

All six sync-validation runs and both timing runs matched the ordinary
24-frame RGBA streams. Each private arm compared three complete snapshots
and checked control decisions where available. Measured dispatches covered
68–81% of the busy intervals in the primary run. Sampled graphics and
compute client counts were stable within each worker. GPU clocks still
varied, and CPU load and sharing affected submission times.

The [short shadow check](../evidence/resident/shadow.json) used 24 warm
and 64 measured passes, 1.5 s idle brackets and a second telemetry reader.
It replaced Zero's verifier transfers with calibrated prior crops. Late
medians were 667 and 824 µs for disabled and enabled Zero, 661 µs for
DLSS and 1,192 µs for FSR4-VK. The 157 µs difference between Zero arms
persisted. The roughly 14 µs reduction on both Zero arms is a sensitivity
check. The different duration and meter schedule prevent assigning all
of it to the crop copies. Profile the post-motion passes before spending
engineering time on removing the verifier.

## Failed energy control

Two NVML signals disagreed even on the [standalone low-activity
control](../evidence/resident/idle.json). Over 12.43 s all 49 readings
showed 0% GPU utilization and 210 MHz. Integrated reported power averaged
**17.94 W**. The difference of the cumulative energy counter implied
**134.64 W**. The four quarter windows ranged from 17.88 to 18.02 W
and from 107.03 to 148.36 W respectively.

The [second sampler](../evidence/resident/sensors.json) also observed
disagreement during the short shadow run. For example, the median PM04
pre-warm interval gave about 27 W from reported power, 184 W from
interpolating the second reader's cumulative energy, and 176 W from
the worker's own counter endpoints. Nine of 32 idle subtractions went
negative in the longer primary run. Excluding 500 ms on both edges
of each interval still gave an implausible median 108 W before PM04.

The traces establish disagreement. They cannot establish a root cause
or prove either signal accurate. **Do not rank these arms by joules.**
Retain historical counter data from this configuration as diagnostics.
Real power comparisons need a qualified meter, matched host activity,
enough stable time in each state, and separate accounting for CPU,
GPU and display scope.

## Scope and repeatability

The nominal 60 Hz clip replays as fast as possible with no presentation.
There is no game render time, display deadline, scanout, input-to-photon
or handheld measurement. The vendor arms receive depth and motion that
Zero cannot see. The NVIDIA compatibility path runs the AMD INT8 model,
with no claim about the stock Radeon stack. The game pilot has no independent
ground truth. The [quality and delivery protocol](../QUALIFY.md) and
[sealed evaluation](HOLDOUT.md) remain separate.

The public records include the input witness, qualification receipt,
four original and four instrumented executable hashes, runtime hashes,
stream hashes, validation receipt and each timing index. Private logs
can be rechecked with the [CPU-only commands](RESIDENT.md). Future
comparisons need newly built probes and matching validation receipts.
