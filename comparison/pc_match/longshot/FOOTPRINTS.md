# Missing samples and narrow boundaries

On the [Cycles walk](ENGINE.md), centers with **partial** low-resolution
support carried most of the large changes. A completely missing surface
sample produced the greatest mean spatial error, but this was rare.
These are diagnostic observations for this particular camera move.

## What the renderer actually saw

One offline CPU worker repeated only the original 24 jittered input
frames. The [instance pass](instance_pass.py) records Cycles' object
index while the normal checks verify each projection, camera and motion
vector. The executable and scene version match the [original engine](../CYCLES.md).
The entire color, depth, motion, reactive, projection and ledger streams
match their frozen digests. The input-only projection errors stay within
the original maxima over input and reference passes.

Each bilinear sample contributes its weight only if both its instance
and class match the measured output center. The `input` category uses
its actual position including the current picture displacement.
`prior_input` uses the previous phase at the position projected with
center flow. The complete tap square must be inside the image for these
categories. Weight zero, between zero and one half, at least one half
but less than one, and one give four levels of support. The bilinear
footprint tests availability at that location. An upscaler can also
use a wider neighborhood or more history. No identity signal reaches
the tested compositor.

Here are the nominal control's [late measurements](../evidence/longshot/footprints.json),
before gradient adjustment. Spatial MAE is the current luma error
against the supersampled target. Temporal counts use the change in
that error after transport with the renderer's flow.

| Current support | Centers | Spatial MAE | Eligible pairs | ≥16 changes |
|---|---:|---:|---:|---:|
| None | 6,132 | 32.59 | 3,789 | 2,428 |
| Less than half | 204,051 | 26.88 | 142,450 | 77,398 |
| Half or more, partial | 818,279 | 11.47 | 672,441 | 158,189 |
| Full | 4,918,330 | 1.31 | 4,694,739 | 141,990 |
| Extends outside | 7,188 | 0.97 | 4,528 | 122 |

In all, there were 5,953,980 centers and 5,517,947 temporal pairs.
The two partially supported groups account for 235,587 of the 380,127
large changes. At output resolution, `projection` classifies the
previous footprint as pure or mixed if its nearest center matches.
If the nearest center differs, 185,821 locations still have some
matching donor weight and 235,213 have none. A further 14,999 project
outside. Those three groups have only spatial scores.

## Candidate differences

The six `fp` aliases refer to the executable hashes in the numeric
record. In fp7, the moving correction's display weight is zero.
The gradient target is 4.516265 across the nine raw streams and equals
the lower vendor gradient. Matching here uses frames 16–23 both for
fitting and scoring, as in the [same-window sensitivity test](SPLIT.md).

| Arm | Raw change | Raw ≥16 ppm | Matched change | Matched ≥16 ppm |
|---|---:|---:|---:|---:|
| Zero control | 3.782 | 68,889 | 3.654 | 66,219 |
| fp1 | 3.763 | 68,938 | 3.649 | 66,543 |
| fp2 | 3.770 | 68,910 | 3.653 | 66,542 |
| fp3 | 3.771 | 68,923 | 3.654 | 66,577 |
| fp7 | 3.787 | 69,066 | 3.658 | 66,407 |
| fp8 | 3.763 | 68,867 | 3.647 | 66,465 |
| fp10 | 3.759 | 68,837 | 3.646 | 66,506 |
| Native Linux DLSS SR | 1.921 | 27,894 | 1.921 | 27,894 |
| FSR 4.1.1 INT8 compatibility | 2.018 | 28,091 | 2.024 | 27,645 |

* A one-sided boundary means at least one orthogonal neighbor has a
  different identity. The `opposed_one` category takes priority if
  different objects occupy both immediate neighbors along either axis.
  `opposed_two` permits the opposing changes up to two pixels away.
  The remaining group is `interior`.
* Of 22,628 centers with immediate opposing boundaries, 12,584 had
  valid temporal pairs. After matching, all six trials increased
  spatial MAE on these centers and added 113–128 large changes.
  fp7 added 128 even with the moving blend disabled.
* The 499,595 pairs with a mixed prior footprint added 781 and 886
  matched events on fp8 and fp10. The raw versions removed 371 and
  503 on those same pairs. Matching changes how often the residual
  crosses a threshold. Inspect both settings.
* For the samples where the nearest previous identity changed but some
  donor weight remained, every trial increased matched spatial MAE.
  With zero previous weight, every trial reduced it. There is no single blanket rule for history rejection.

## A diagnostic available in post

At the nominal jitter-corrected center and four orthogonal neighbors
sample the input bilinearly and use `(R + 2G + B) / 4` in code values.
For each axis with center C and opposite neighbors L and R, compute
`max(min(C−L,C−R), min(L−C,R−C))`. Use the larger of the two axes.
Positive values detect opposing differences of the same sign.
The proxy needs only color and the known jitter. It assumes the nominal
jitter coordinate and makes no allowance for a pinned overlay.

Only 2.52% of all centers have opposing identity boundaries within two
pixels. Among centers where this proxy is at least 8 but less than 24,
29.17% do. At 24 and above the fraction is 35.53%. Together these bins
identify 48.83% of such centers. They also flag many ordinary surfaces.
In the moderate range, fp8 and fp10 added 506 and 598 raw severe events.
At higher contrast, both improved this raw count while worsening spatial
MAE. This suggests an experiment with selective blending. The association does
not establish that suppressing the correction will improve a new shot.

## Recheck and extend locally

Use the same `L`, `CACHE`, `REPLAY` and `WORK` as in the [Cycles
recipe](ENGINE.md). `ANALYSIS` must be an `engine_split.py` result
for this case with `--minimum --retain`. The first command starts
only the installed Blender CPU renderer. It uses offline factory mode
and a disposable profile, then retains the low-resolution indices.
The next two commands are CPU scorers. Use an owner-only directory.

```sh
env THOR_JOBS=1 python3 -B "$L/engine_ids.py" \
    "$CACHE/turbine-walk" "$WORK/walk-ids"
env THOR_JOBS=1 python3 -B "$L/support.py" \
    "$CACHE/turbine-walk" "$REPLAY/turbine-walk" "$ANALYSIS" \
    "$WORK/walk-ids" "$WORK/walk-support"
python3 -B "$L/support_receipt.py" "$ANALYSIS" "$WORK/walk-ids" \
    "$WORK/walk-support" "$WORK/walk-receipt.json"
```

Keep the identity directory for later candidates on the same shot.
`support.csv` stores joint counts, including the object's class,
boundary shape, two input support levels, previous projection and
color-only proxy. The receipt independently verifies the identity,
raw and matched totals and includes each group's marginal sums.
`proxy_shape` rows list the proxy bin, total sample count and four
boundary counts in the order shown under `groups.shape`.
All artifacts stay local. No engine or live game data is bundled.
