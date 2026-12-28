# When four matching samples imply movement

**The wire pan improved. Keep the AA change out of the default.**
The controller uses only colour, projection labels and post estimates. It
can recover detail on a moving fence even when a pattern returns after four
frames. The improvement came with extra shimmer on the periodic test and
small regressions on other camera paths.

## What changed

In a moving view, a patch may repeat at the same projection to within
one code while changing sharply between projections. When the local motion
fit is unreliable and that shift covers the cell, AA records a short
warning in the fourth component of the existing motion-age buffer. Two
gathers let it spread for up to three subsequent draws, only across
another strong repeat. Values 5–8 are disjoint from the existing 0–4
activity guard, which clears the warning on transition. A nearly stationary
estimate that would reuse a confident repeat now caps the prior sample
count at 0.1. The rule leaves screen pins, motion vectors and the rest
of the detector intact. The full [source difference](evidence/aa/index.json)
is a research override of the half pass.

## Replay on the RTX 3080 Laptop

The [23 matched conditions](evidence/aa/deltas.csv) include 14 versions
of a single pan. The same 17 frames locked and 14 received post motion
in each run. The following differences subtract [RW2](POST_RESULTS.md).
Higher PSNR and smaller error are better. Detail loss is in percentage
points, large errors are pixels per million with any RGB error at least 64.

| Camera | PSNR dB | Tracked flicker | Large errors | Matched HF error | Detail loss |
| --- | ---: | ---: | ---: | ---: | ---: |
| Turbine pan | +0.37002 | −0.34959 | −128.38 | −0.07291 | −0.332 |
| Turbine walk | +0.00002 | −0.00004 | 0 | −0.00001 | 0 |
| Station pan | −0.00123 | +0.00026 | +1.97 | −0.00002 | +0.004 |
| Station walk | −0.00006 | −0.00004 | −0.28 | +0.00007 | +0.002 |
| Wind | −0.00521 | +0.00993 | +11.98 | +0.00227 | +0.025 |
| Both stills | 0 | 0 | 0 | 0 | 0 |
| All 23, equal weight | +0.01510 | −0.01348 | −3.65 | −0.00288 | −0.010 |

PSNR improved five times, tied four and fell fourteen times. Tracked
flicker increased thirteen times. The large gain on one shot dominates
the mean. Against the same precision control without post motion, AA
gained 0.390 dB. It averaged 1.684 dB below integrated DLSS SR 310.9.16
and 1.756 dB below the FSR4-VK 4.1.1 INT8 provider. The latter measures
a Vulkan port running on NVIDIA hardware. Four [balanced rounds](evidence/aa/meter.json)
matched the pinned images on all 16 runs. The 48 settled dispatches per
method put AA at 2.778 ms median, 2.864 ms p95, DLSS at 1.179 and
1.190 ms, and FSR4-VK at 2.835 and 3.080 ms. The meter cannot establish
an end-to-end latency, power or handheld performance win.

The [original scores](evidence/aa/scores.json) retain the two sets of
measurements before each comparison is rounded to seven significant
digits. Repeating the subtraction on the printed columns alone gives
two values for the change in matched luma error on the turbine pan,
−0.4889301 and −0.488930. The checker reproduces every printed delta
against both controls and both vendors before subtracting the two
original scores. The change is −0.488930.

## Independent periodic check

Each [chart](REPEATS.md) has 24 frames. Nine paths combine three motions
and three resolutions. The broad stripe's RMS error and large-error
count dropped in all nine. Its change in registered residual rose on all
six exact returns and fell on all three drifting paths. On the matched
512-wide source the RMS error fell by 23.95 codes while that change
increased by 9.32. On the drifting 512-wide source both fell, by 11.72
and 10.28 respectively. A score pooled over speed conceals this reversal.

The [instrumented pair](evidence/aa/repeat-post.json) and the fixed public
executables agreed byte for byte on 864 CPU Vulkan outputs across both
arms and modes. The [disabled control](evidence/aa/repeat-off.json) also
matched between arms. The chosen labels and lock counts agreed throughout.
Confidence changed on 56 draws in the [verified transfer](evidence/aa/transferred.json).
This check says nothing about Android delivery or the two reserved game takes.

## Reproduce

From this directory run the following with a fresh path for PATCH.

```sh
python3 -B trial_delta.py evidence/rw2 evidence/aa
python3 -B repeat_delta.py evidence/rw2 evidence/aa --write-patch "$PATCH"
python3 -B -m unittest test_repeat_delta test_repeat_transfer test_trial_delta
```

For a verified reconstruction run `python3 rebuild_post.py evidence/aa/index.json "$TOOLS" "$NEW_DIR"` from this directory. For manual checks on the original experiment, apply the extracted patch
with `git apply --no-index "$PATCH"`. Rebuild `compositor/jsr_acc_half.frag`
with NDK 28.2.13676358 glslc and `-O -DJSR_POST=1`. Validate using
`spirv-val --target-env vulkan1.0` and use
`header("jsr_post_half.frag", spv)` from `tests/resolve/check.py` for
`jsr_post_half_frag.h`. Match the source, binary and header in the index.
The ordinary version compiled without the define must retain its original
hash. Repeat [qualification](QUALIFY.md) with the full precision-control
matrix, post motion and RW2 as peer. Check all [joint tails](evidence/aa/tail.csv)
against the common reference before interpreting any movement score.
