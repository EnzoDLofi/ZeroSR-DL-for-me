# Motion residuals at comparable edge contrast

On the [opening shot](PILOT.md), all four experimental controllers
reduced average frame-to-frame change. They also softened edges. After
matching average edge contrast, fx4 still reduced the mean change by
13% but increased the count of large changes by 12%. Use both figures
when comparing display blends. None of the four candidates closed the
gap to the two providers on this tuning shot.

## Run one new candidate

Follow the [private replay procedure](README.md) to obtain `input`,
`replay` and `receipt.json`. Set `CANDIDATE` to a new `chain_replay`
binary. This operation starts one isolated Zero process. It never
launches the game or loads either vendor runtime.

```sh
env THOR_JOBS=1 python3 -B "$L/split.py" \
    "$WORK/input" "$WORK/replay" "$WORK/receipt.json" "$WORK/profile" \
    --binary trial "$CANDIDATE"
```

Use lowercase names and a fresh private output each time. Repeat
`--binary NAME PATH` for other candidates. `--retain` keeps the
candidate pictures. To analyze a saved `score_zero.py --retain`
directory with just the CPU, pass `--candidate NAME DIRECTORY`.
Add `--all` to show the original provider replays, spatial controls
and live output as well. Use `--minimum` for a second pass at the
lowest average gradient in the measured set including both providers.
The [Cycles cross-check](ENGINE.md) also supports this option.
The required camera and depth conventions and
worker identities are checked against the existing receipt. Every raw
pair's mask count, residual sum, gradient sum and threshold count must
reproduce its independent `consistency.csv` row exactly.

## What changes in the diagnostic

The printed `change`, gradient, sign and threshold statistics use
5,606,849 common, depth-consistent pairs ending at frames 16–23. Change
is mean absolute luma disagreement with the motion-warped previous
image in 8-bit sRGB codes. A severe event is a difference of at least
16 codes. The second threshold is 32. Both rates count individual
pixel pairs per million. Gradient is the mean absolute difference to
the right and lower neighbors, equally weighted.

* **Raw** leaves the worker output unchanged.
* **Split** uses pairs ending at frames 8–15 to match each image
  stream's mean gradient to the lower of the two provider gradients
  (2.43651). The filter then stays fixed for frames 16–23. This tests
  whether a scalar adjustment transfers across a short camera move.
* **Exact** fits and evaluates on the same eight late pairs using
  the same rule (2.57514). It is a sensitivity test. Filtering can
  change the gradient distribution, edge contrast and temporal
  behavior. Matching one statistic gives no guarantee of equal
  detail, sharpness, fidelity or human preference.

Each adjustment mixes the original luma with one separable
`[1 4 6 4 1] / 16` convolution on each axis, clamping at image edges.
Bisection solves for one coefficient on [0, 1]. An unreachable target
reports `unmatched`. The diagnostic never sharpens a candidate, changes
its inputs or feeds the adjusted pixels back into temporal history.

## Results on the pilot

Each row shows the raw late result followed by the same-window check.
The [numeric receipt](../evidence/longshot/split.json) includes all
three settings, source and executable hashes, and fx4's group counts.
Labels fx1, fx4, fx5 and fw5 identify private experiments by their
executable digests. They are not shipping mode names.

| Method | Raw change | Raw gradient | Raw ≥16 ppm | Exact change | Exact ≥16 ppm | Exact ≥32 ppm |
|---|---:|---:|---:|---:|---:|---:|
| Zero control | 2.527 | 3.351 | 21,962 | 2.038 | 12,390 | 1,130 |
| fx1 | 2.093 | 2.859 | 18,278 | 1.921 | 14,722 | 1,752 |
| fx4 | 1.786 | 2.602 | 14,143 | 1.771 | 13,863 | 2,089 |
| fx5 | 1.833 | 2.640 | 14,431 | 1.795 | 13,713 | 1,997 |
| fw5 | 1.833 | 2.640 | 14,435 | 1.795 | 13,714 | 1,996 |
| Native Linux DLSS SR | 1.026 | 2.591 | 2,768 | 1.019 | 2,741 | 463 |
| FSR 4.1.1 INT8 compatibility | 1.068 | 2.575 | 3,342 | 1.068 | 3,342 | 512 |

With the split fit, fx4's mean was 1.634 at gradient 2.334, compared
with the control's 1.976 at 2.475. The ≥16 count was almost flat
(135 more events), while ≥32 increased by 2,300. Raw fx4 actually
removed 43,845 events at ≥16 and 4,723 at ≥32. The exact fit mixes
37.1% smoothed luma into the control and 1.8% into fx4. This explains
why the edge trade-off warrants a check in all three modes.

## Where the large changes occur

At exact matched gradient, fx4 removed 13,949 severe events and
introduced 22,204. That gives 8,255 net extra events at ≥16 codes.
The ≥32 count rose from 6,337 to 11,712. The following groups overlap.

* Every frame and phase showed an increase. Motion of 1–3 output
  pixels per frame accounted for 7,364 of the net extra events.
* Recentered spatial edges of at least 8 codes accounted for 7,634.
  Where the local edge was 32–64 codes, even mean change increased
  by 0.34. That group accounted for 2,441 net extra ≥32 events.
* 5,755 net extras had a complete eight-step trajectory. The subset
  with just one valid step was also enriched, adding 1,091 events
  among 196,000 pairs. Depth failures on the current pair are excluded.
  Interrupted earlier tracks are a visibility proxy. They include
  borders and motion inaccuracies as well as possible disocclusions.
* 7,404 net extras had a motion jump below one pixel among the eight
  neighboring input samples. Depth divided by the near distance in
  the ranges [6, 10) and [20, 30) accounted for 6,981 net extras.
* Of the newly severe events, 7,737 had no severe eight-neighbor in
  the new frame. The busiest 5% of 32×32 frame tiles held 7,908
  newly severe events out of 22,204. This is spread across the shot.

## Phase and tracking

The reference for signed jitter is the recentered spatial output.
Average its central-difference gradients at the current center and
warped prior center. Dot that gradient with previous minus current
picture displacement in output pixels. Assign zero to the predictor
where a central difference would cross a border. `jitter_slope` is
the regression through zero of signed luma change on this predictor.
Rotate displacement by 90° for a separate perpendicular check.
Spatial Zero gave a raw slope of 1.178 and recentering reduced it
to −0.022. Raw temporal Zero measured +0.004 and fx4 +0.008. This
weak signed alignment cannot exclude local or nonlinear phase errors.

Starting at each eligible output center in frame 23, follow nearest
input motion, sampling luma bilinearly at the transported point.
A trajectory needs all 16 samples from frames 8–23 and the same depth
agreement rule as each adjacent pair. This left 562,366 complete
tracks. Long tracks favor continuously visible surfaces. For each
track average the four samples at each phase. The four phase means
`a b c d` contribute `((a-c)^2+(b-d)^2)/8` to four-frame power
and `((a-b+c-d)/4)^2` to alternating power. Average power over
tracks before taking square roots. A phase range event requires
`max(a,b,c,d) - min(a,b,c,d) >= 16`. These are luma variations,
which can include real changes. They do not prove reconstruction error.

Raw four-frame RMS fell from 1.305 to 1.019 for fx4. The two provider
values were 0.531 and 0.602. Control and fx4 had 4,212 and 2,254 raw
range events. With the exact filter applied to the entire track, the
corresponding counts were 1,658 and 2,160.

## Read the detailed file

`split.json` includes a `columns` key for the region arrays. Here
`old` means the control using the selected filter, and `new` means
the tested reconstruction using its own fit for that filter. A group
of bins partitions the whole late window. Bins are zero-based and a
sample on a boundary belongs to the higher bin.

| Group | Boundaries or encoding |
|---|---|
| `frame`, `phase` | End index of the pair, or that index modulo four |
| `speed` | Output pixels per frame at 0.25, 1, 2, 3, 5, 8, 12, 16 |
| `edge` | Maximum absolute difference to a four-neighbor in current recentered spatial luma at 2, 4, 8, 16, 32, 64, 96 |
| `depth` | View distance divided by near at 2, 3, 6, 10, 20, 30, 50, 100 |
| `depth_ratio` | Largest current-to-eight-neighbor depth ratio, larger divided by smaller, at 1.01, 1.05, 1.1, 1.25, 1.5, 2 |
| `flow_jump` | Maximum eight-neighbor flow difference at 0.1, 0.25, 0.5, 1, 2, 4, 8 output pixels |
| `history` | Consecutive valid backward steps, capped at 8 |
| `joint` | Bits 0–4 flag edge ≥16, depth ratio ≥1.05, motion jump ≥1, history <8 and speed ≥5 |

`cluster` records total tiles, tiles with newly severe events, and the
numbers of such events in the busiest 1% and 5%. Each frame has its
own tiles, including partial tiles at image borders. Neighbor checks
use eight output neighbors and only count eligible pairs.

To reproduce the condensed record locally, recheck the same saved
streams with `split_receipt.py`. Supply the first three arguments
of `split.py`, the completed analysis directory and a new receipt
path. Repeat `--candidate NAME DIRECTORY` for every extra retained
stream, including those created by `--binary --retain`. Choose
`--example fx4` for the detailed control comparison above.
