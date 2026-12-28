# Estimating motion between samples

The [AD follow-up](SURFACE_MOTION.md) compares local motion hypotheses
where nearby tile estimates disagree. It keeps AC as a measured control.

## AC follows the moving surface for longer

**Prefer AC to AB for further testing.** AC recovers the reverse-pan
double strip that failed in AB. On the 23 matched conditions it improves
both PSNR and registered flicker over RW2 in the same 22 cases. The
exception is a stationary shot. All 21 moving conditions still lose both
measures to both integrated upscalers.

AC keeps AB's velocity correction and makes two changes in the
[measured shader patch](evidence/ac/index.json). A crossing on repeating
texture needs consistent evidence along an edge when the scene mixes
stationary and moving surfaces. A moving world pixel with supported history
can retain more of that history, up to a minimum weight of 0.48. Larger
disagreement lowers the floor to 0.30. Stationary, pinned and unsupported
samples get no extra weight. No flow or depth comes from the game.

### One vote per trajectory

Fourteen extra conditions reuse the Station pan. The table below uses the
[six primary Station paths](STATION.md) and three [Cycles paths](CYCLES.md).
It keeps every frame, phase and measurement of a given trajectory together.
Values are AC minus the comparison. Higher PSNR and lower flicker are
better. Brackets cover the central 95% of the paired nine-path bootstrap.

| Comparison | PSNR change, dB | Registered flicker change | PSNR wins | Flicker wins |
|---|---:|---:|---:|---:|
| RW2 | +0.057 [+0.008, +0.144] | −0.078 [−0.150, −0.025] | 8/9 | 8/9 |
| AB | +0.009 [−0.001, +0.020] | −0.043 [−0.070, −0.018] | 6/9 | 8/9 |
| Same filter with post motion off | +0.426 [+0.288, +0.587] | −0.984 [−1.251, −0.721] | 9/9 | 9/9 |
| DLSS SR 310.9.16 | −1.158 [−1.723, −0.521] | +3.204 [+1.974, +4.341] | 2/9 | 0/9 |
| FSR 4.1.1 ML INT8 via FSR4-VK | −1.440 [−2.215, −0.521] | +3.158 [+1.977, +4.181] | 2/9 | 0/9 |

The [calculator](camera_delta.py) counts the 387,420,489 possible ordered
draws by their 24,310 distinct count vectors. The paths come from two worlds
used in development. These intervals describe sensitivity to the selected
paths and cannot establish general performance across games. Including all
14 pan variants inside the single pan vote changes the RW2 comparison to
+0.058 dB and −0.083 flicker. The corresponding gaps to DLSS and FSR4-VK
remain −1.133 and −1.422 dB. The two stills provide both PSNR wins.

### Where AC still fails

* With equal weight on [all 23 conditions](evidence/ac/deltas.csv), AC
  gains 0.046 dB over RW2, reduces registered flicker by 0.129 and removes
  108 severe errors per million pixels on average. It loses an extra
  0.84 percentage points of detail on the TAA pan and 0.38 on the soft
  pan. The stationary Station view loses 0.00086 dB.
* Against ordinary accumulation the [six earlier paths](evidence/ac/world.csv)
  gain 0.144 dB on average. The town cut loses 0.069 dB and adds 14 severe
  errors per million. Keep cuts as a separate release check.
* On the [game development pilot](evidence/ac/rows.csv), residual changes
  above 32 codes fall from 961 to 897 per million versus RW2 and from
  718 to 665 after split contrast matching. A blurred result can also score
  well here. There is no independent high-resolution target for this pilot.
* The [repeat chart](REPEATS.md) exposes small losses on individual strips.
  The [Android timing study](ANDROID_POST.md) measures the same shader set.

The [RTX 3080 Laptop run](evidence/ac/meter.json) has 48 settled measurements
per arm. The median and p95 were 3.182 and 3.518 ms for AC, 2.006 and
2.342 for the disabled control, 1.489 and 1.813 for DLSS, and 3.280 and
3.607 for FSR4-VK. AC round medians spanned 2.849–3.454 ms. All four
rounds repeated each arm's output bytes. Timing varies enough to make a
cross-run AB cost comparison unreliable. The [power limitations](METER.md)
still apply.

```sh
python3 -B -m unittest test_camera_delta test_trial_delta test_repeat_delta test_android_post
python3 -B camera_delta.py evidence/rw2 evidence/ac --peer evidence/ab
python3 -B trial_delta.py evidence/rw2 evidence/ac
python3 -B repeat_delta.py evidence/rw2 evidence/ac
python3 -B rebuild_post.py evidence/ac/index.json "$TOOLS" "$RUN/ac"
```

The control, instrumented and comparison workers rebuilt byte for byte.
The comparison worker is `ef907125e3a28919` (SHA-256 prefix).

## AB velocity control

The AB replay corrects motion from the images and projection offsets. It improves
PSNR on 21 of 23 paired shots over [RW2](POST_RESULTS.md). The gain is concentrated
in two pans. Registered flicker gets worse on 14 shots. On periodic detail the
new estimate can choose the wrong direction despite a better whole-frame result.
Keep this as an experiment.

### What changed in AB

The [archived changes](evidence/ab/index.json) update three shaders together.

* A short fit against the preceding input complements the four-frame fit to
  the same projection. The [trained coefficients](https://github.com/daniel-h-0/zerofg-neuron-plus/blob/main/integration/droiddeck-dev/zerosr/temporal_bench/motion/VELOCITY.md)
  correct the vector. Two signed 5-bit adjustments share the spare half-float
  channel. Unpack the four neighbours first, then interpolate in vector space.
* The half-resolution pass looks for adjacent evidence that a repeated pattern
  moved. Above a static-vote threshold it keeps the stationary estimate. Its
  failures on exact repeats motivated a separate test of a longer crossing.
* The display pass interpolates the flow inside a coherent moving region
  and reduces the curvature boost on a filtered source. The screen and phase
  checks still apply. No engine velocity, depth, reactive mask or reference
  picture enters the post path. These scores include all three changes.
  [Replacing the field with engine motion](MOTION_CONTROL.md) remains a
  separate diagnostic.

### Paired AB measurements

The [23 matched shots](evidence/ab/coverage.csv) and development pilot each
had 17 registered and 14 enhanced sources out of 24. Each calculation
compares the same frame, crop, jitter and exposure. The
[direct differences](evidence/ab/deltas.csv) use one vote per camera condition,
including several changes to the same pan. The shifts, half size, engine
transitions, fixed projection and resize diagnostics are separate. Use
[trial_delta.py](trial_delta.py) to recover the difference from RW2.

| AB minus | PSNR dB | Registered flicker | Severe ppm | Matched HF error | Lost detail, points |
|---|---:|---:|---:|---:|---:|
| RW2 | +0.0287 | −0.0325 | −12 | −0.0092 | −0.046 |
| Same spatial filter without post motion | +0.4034 | −0.9198 | −694 | −0.2350 | −1.302 |
| Integrated DLSS SR 310.9.16 | −1.6708 | +4.5262 | +3,693 | +1.1340 | +8.358 |
| FSR 4.1.1 ML INT8 via FSR4-VK | −1.7419 | +4.0898 | +3,032 | +0.8882 | +6.910 |

PSNR favours higher values. The other columns favour lower values. AB clears
the ordinary control on all 23 PSNR scores. The two static shots are still
the only PSNR wins over either integrated arm. Turbine pan gains 0.348 dB over
RW2 and the soft pan gains 0.177. The tram and bare pans lose 0.0076 and
0.0036 dB. The TAA pan adds 0.49 points of lost detail. On the
[six additional shots](evidence/ab/world.csv) the mean PSNR advantage over
ordinary accumulation changes from 0.0499 dB to 0.1050 dB. The town pan
and town cut still lose.

On the [development game pilot](evidence/ab/rows.csv) the raw residual
above 32 codes drops from 961 to 950 per million. It falls from 718 to 704
in the split fit. This measures temporal variation with no true high-resolution
reference. Keep it separate from the reconstruction comparison.

All nine [repeat cases](REPEATS.md) reduce RMS error in the broad band.
Three raise its temporal variation, by 1.05, 11.55 and 13.45 codes. The
reverse 455 × 255 double strip adds 7.51 RMS, 10.38 temporal and 12,595
severe pixels. The [transfer check](evidence/ab/transferred.json) matches all
864 full displays across the diagnostic and public workers. The two disabled
arms also agree with each other.

The [RTX 3080 Laptop run](evidence/ab/meter.json) gives 48 settled GPU
measurements per arm. AB median and p95 are 2.828 and 3.121 ms. DLSS takes
1.187 and 1.531 ms and FSR4-VK takes 2.841 and 3.487 ms. AB round medians
span 2.811–2.848 ms. The [earlier RW2 run](evidence/rw2/meter.json)
spans 2.798–2.813 ms. Compare the overlap and the [meter limits](METER.md)
before assigning a cost. No per-method power or panel latency claim follows.

## Independent velocity readback

The [observation program](velocity_probe.py) rebuilds the ledger worker and
one copy that also reads the screen grid and projection record. On the four
development paths every display and every byte of the original seven planes
matches. It predicts the vector fields on the CPU from the source channel,
labels and observed tile inputs. This tests the correction downstream of the
tile estimate. It shares the least-squares solver with training.

[Full results](evidence/velocity.json) cover 1,766,592 interior positions on
frames 12–23. Four packed pairs differ from the rounded CPU prediction. The
largest difference from the continuous code is 0.587 step or less. One
floating baseline differs by more than 0.001 output pixel. Two sites need
the interpolation check. Both fields agree at each of these sites when the
same tile input changes by at most 0.0001 output pixel. This is a sensitivity
check. The original disagreements remain counted. The maxima are absolute
code error, code error away from gather ties, baseline error, and baseline
error away from ties.

One useful regression is the walk at frame 15, grid centre (658, 410).
Using direct division produces −12.499878 input pixels after four frames.
Reproducing the shader's normalized FP32 texture coordinates gives −12.500068.
These round to adjacent pixels. The [regression test](test_velocity_probe.py)
includes the four tile values and preserves the normalization step.

## Reproduce

Start in this directory with a fresh private output parent $RUN, the Linux
shader tools from NDK 28.2.13676358 in $TOOLS, the cc7a51d native source
directory in $CPP and the 5e3228a equivalent in $PROBE_CPP. Use the
[qualified development archive](QUALIFY.md) and the exact fit from the
[velocity training guide](https://github.com/daniel-h-0/zerofg-neuron-plus/blob/main/integration/droiddeck-dev/zerosr/temporal_bench/motion/VELOCITY.md).
Run builds and scoring through the workspace host slot helper. For the probe
use software Vulkan with the Khronos validation layer available. The ledger
uses its own replay revision and a 60 s first-compilation fence timeout.

~~~sh
python3 -B -m unittest test_velocity_probe test_trial_delta test_repeat_delta test_repeat_transfer
python3 -B trial_delta.py evidence/rw2 evidence/ab
python3 -B repeat_delta.py evidence/rw2 evidence/ab
python3 -B rebuild_post.py evidence/ab/index.json "$TOOLS" "$RUN/ab"
python3 -B rebuild_post.py evidence/ab/index.json "$TOOLS" "$RUN/rw2" --control
for label in ab rw2
do
    ZERO_POST_MOTION=1 sh "$RUN/$label/temporal_bench/build_chain.sh" "$CPP" "$RUN/$label.zero"
    sha256sum "$RUN/$label.zero"
done
python3 -B velocity_probe.py evidence/ab/index.json "$TOOLS" "$ARCHIVE" "$PROBE_CPP" "$FIT/weights.npz" "$RUN/probe"
~~~

[Reconstruction](rebuild_post.py) checks the baseline source hashes, canonical
diff, disabled shader binaries on both sides, enabled variants, generated
headers and final inputs. The index names the expected public executable
under `fixed` and the comparison executable under `peer`. These tests
leave both reserved takes untouched.
