# Motion detail on Adreno 740

In two 1080p reconstructions, AC improved peak signal-to-noise ratio (PSNR)
and reduced registered flicker and severe errors against [RW2](POST_RESULTS.md)
on both drivers. The difference between the two motion shaders is small.
The large difference is between enabling and disabling post motion. The
extra work fits 60 Hz on Turnip in isolation. The system driver cannot
sustain 60 Hz for either motion shader here.

[Measurements and hashes](evidence/android-post.json) ·
[Independent replay audit](android_post.py) ·
[Matched laptop measurements and failure cases](VELOCITY_RESULTS.md) ·
[Offline checks](test_android_post.py)

## What ran

Both workers start from `6a5cd434`. RW2 is the reference motion shader.
AC combines a locally estimated change in velocity with stricter tests for
crossing a repeating edge and a history floor for supported world motion.
The inputs to Zero are RGSS4 colour, frame timing and projection labels.
The mask, motion, geometry and high-sample reference are offline scoring
inputs. The ordinary control in these tables retains jitter accumulation
with the same filter and post motion switched off.

These ARM64 Vulkan replays ran in isolated processes on the same A740 on
28 December 2026. Driver 18 was Turnip `3782594234`, driver 8 the system
Qualcomm driver `69e13475cb`. Each of the four driver and size combinations
ran ordinary RW2, ordinary AC, AC and RW2 in that order. The two ordinary
readbacks were byte-identical in all four comparisons over 24 frames each.
The motion shaders each reported 14 enhanced sources per picture run.

## How much did the pictures change?

Each score uses frames 12–23. The retained predecessor at 11 supports the
first temporal difference. Count a severe pixel if any RGB channel differs
from the target by at least 64 codes. Flicker is RMS change in registered
luma error. Compare within each shot, since the two scorers differ at edges
and when motion leaves the image.

| Input and driver | PSNR dB, ordinary / RW2 / AC | Flicker, ordinary / RW2 / AC | Severe per million, ordinary / RW2 / AC |
| --- | ---: | ---: | ---: |
| Station pan 720p, Turnip | 28.201 / 28.589 / 28.615 | 11.023 / 9.963 / 9.861 | 8172 / 7347 / 7254 |
| Station pan 720p, system | 28.212 / 28.610 / 28.636 | 11.032 / 9.954 / 9.853 | 8120 / 7290 / 7189 |
| Forest walk 540p, Turnip | 26.285 / 26.405 / 26.422 | 9.131 / 8.446 / 8.395 | 11467 / 10284 / 10031 |
| Forest walk 540p, system | 26.288 / 26.400 / 26.418 | 9.132 / 8.455 / 8.405 | 11478 / 10303 / 10070 |

Station matched high-frequency error fell from 6.105 to 6.095 on Turnip
and from 6.085 to 6.075 on the system driver. Mean absolute error increased
by about 0.002 on both. Forest boundary luma error fell from 17.077 to
17.054 and from 17.085 to 17.056. The system driver's actor error rose
from 4.713 to 4.733. The forest detail projection remained near 0.266 in
both motion passes, down from about 0.303 with ordinary accumulation.
A calmer picture can still look too soft. The visibility breakdown uses a
separate 32-code luma threshold. Do not merge it with the RGB severe counts.

## Work per source

Each timed process used 192 inputs. Exclude the first 72. Independently
verify every timestamp, label, cache transition and terminal mode count.
There were 7,680 measured source positions. Every grid label matched.
The motion counter covered 181 of 192 inputs on a fresh cache and 182
on a reused one. It is a process total. These are offscreen measurements
with readback and a median GPU frequency of 615 MHz for every run.

Each time below is the median of run medians in milliseconds. Each motion
column at 60 Hz has four runs of 120 observations, split across mirrored
orders. Ordinary is the disabled AC worker, two runs. A late completion
means the time from input to signalled completion exceeded one source
period. This includes work outside the GPU timer.

| 60 Hz | GPU, ordinary / RW2 / AC | Input to completion, ordinary / RW2 / AC | Late, RW2 / AC out of 480 each |
| --- | ---: | ---: | ---: |
| Station 720p, Turnip | 3.645 / 10.049 / 10.946 | 5.294 / 11.777 / 12.703 | 0 / 0 |
| Station 720p, system | 8.500 / 19.690 / 20.446 | 11.047 / 22.410 / 23.160 | 480 / 480 |
| Forest 540p, Turnip | 2.885 / 8.478 / 8.806 | 4.556 / 10.165 / 10.513 | 0 / 0 |
| Forest 540p, system | 6.123 / 15.357 / 15.648 | 8.565 / 18.048 / 18.235 | 463 / 465 |

All ordinary timings stayed within one period. At 30 and 40 Hz every motion
run stayed within a period on both drivers, one run per condition. The
system 720p AC run at 40 Hz peaked at 24.395 ms, leaving 0.605 ms. A full
game, generator, compositor, scanout, energy and long-run thermal behaviour
are outside this test. For game delivery see the independent
[private-build study](https://github.com/daniel-h-0/zerofg-neuron-plus/blob/main/integration/droiddeck-dev/zerosr/measurements/GAME_CHAIN.md).

## Rechecking the evidence

The raw captures stay private. The JSON retains their hashes, both worker
identities, the per-run summaries and the independent reference hashes.
The worker recipes use Android API 33, `ZERO_POST_MOTION=1`,
`LIVE_REPLAY=1` and `REPLAY_DRIVER=1`. Station uses the existing
[motion intervention](MOTION_CONTROL.md) reference and scorer. Forest
uses a separately rendered 64-sample walk at 30 Hz with fixed HUD, seed
2041, 24 RGSS inputs and the [visibility scorer](https://github.com/daniel-h-0/zerofg-neuron-plus/blob/main/integration/droiddeck-dev/zerosr/temporal_bench/score.cpp).
Its input image stream and labels had to match the staged packet byte for byte.

Run `python3 -B -m unittest test_android_post` from this directory for the
retained checks. For a new audit of the original private data, pass the three
capture directories and their event digests, the packet manifest digest,
the two reference directories and the two scorers to
`python3 -B android_post.py` as described by `--help`. The script rereads
all trace files, rejects altered cache histories or driver substitutions,
recomputes the scores from the retained 13-frame tails and writes to a fresh
path. The aggregate tests alone cannot remeasure a device.

## Checking the Android library against a measured trial

[stage_post.py](stage_post.py) creates a disposable Neuron+ checkout with
one measured shader variant. This keeps the existing runtime choice. Build
the variant in isolation, using a separate output directory. The preparation
requires both repositories' local Git history and the pinned NDK compiler.
It does not install or activate anything.

```sh
# From this directory. Use a fresh child of a private scratch directory.
idx=9fff9e4d996899c8eb0ff615b3088902ff8d2259a1452174a84175f2f128e99e
rev=1e22e26b542cec6088b23b29429b1de210285487
tools="$ANDROID_HOME/ndk/28.2.13676358/shader-tools/linux-x86_64"
python3 -B -m unittest test_stage_post
python3 -B stage_post.py stage evidence/ab "$idx" "$NEURON" "$rev" "$tools" "$WORK/post-ab"
# Follow integration/droiddeck-dev/BUILDING.md inside the staged checkout.
# Pass the built library or extract lib/arm64-v8a/libdroiddeckwayland.so from the APK.
python3 -B stage_post.py verify evidence/ab "$idx" "$WORK/post-ab" "$LIBRARY"
```

The first step rechecks the matched comparison and repeat chart, reconstructs
both shader sets, and compares the integration's entire shader baseline. It
records the original inventory digest, changed paths, original and replacement
hashes and worker identity in the checkout's `EXPORT.json`. The verifier
accepts the staged files or one local commit of that exact change. It checks
the inventory against the parent, looks for each of the three motion programs
and eight ordinary programs exactly once, and rejects stale variants.
This checks embedded program bytes. Invocation, delivery and viewing quality
need separate measurements.

On December 28, the AB example produced the expected seven changed files.
The 5e3228a compositor build passed its ABI check and all 11 shader checks
(library SHA-256 `85fb4afa504cfce29bd9f94b36ff029121c8c631b441c21da34adfffee8a403a`).
The unchanged shader set from a previous signed package failed the same AB
check at `jsr_post.frag` as expected.

The same check passed AC with Neuron+ `a874603527403127d3781cb384128f3108bbce81`
and comparison receipt `f5f7a2067011cdd8766bc137f4527c51e8fa64c1d31048e609b74e3c3d4baf65`.
Use `evidence/ac` for both commands. Its independently built 5e3228a
compositor passed all 11 checks, SHA-256
`8a467cb5afd18f06e24abfd59af57f015b511ef6026e8f2beed18d73006caed4`.
The three changed shader headers and coefficient file from the comparison
also matched those used in the Adreno replay above.
