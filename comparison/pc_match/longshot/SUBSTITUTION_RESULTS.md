# Which part of the gap is motion?

**Prioritize the current velocity estimate on thin geometry, then
check whether reprojected samples are still visible.** Feeding the
final R7 resolve renderer motion reduced matched large temporal errors
by 30% on pan and 22% on walk. The remaining event rate was still
about twice the rate from either integrated provider. An input-depth
check caught some newly exposed background but destabilized stationary
edges. These [privileged diagnostics](SUBSTITUTION.md) never ran
inside the product or on any game take.

The [run index](../evidence/substitution/index.json) records the worker
and shader identities, controls and table digests. Each 24-frame shot
contains 43 R7 replays with common 768×432 shifted colors, labels and
camera state. All 43 settings include post-motion. Here **off** means
no diagnostic override. The integrated rows are the byte-verified
controls from the [same inputs](../CYCLES_RESULTS.md). DLSS uses
Linux NGX 310.9.16. FSR4-VK runs AMD 4.1.1 INT8 via the compatibility
provider. This comparison uses a laptop RTX 3080. Stock Radeon and
handheld costs remain open.

The diagnostic worker in strict off mode uses the original shader
with the expanded resource layout. It reproduced the control bytes
for every path. The augmented shader with all switches off changed
3, 6 and 0 pixels out of 17,915,904 on pan, walk and still respectively,
each by one RGB code. A constant depth field reproduced motion alone
byte for byte. Three additional pan replays with Khronos synchronization
validation reproduced off, display motion with depth and input motion
with depth. These checks cover desktop replay. They give no display
timing or scanout evidence.

## Motion accuracy

Each cell reports settled display PSNR in dB, registered flicker in
luma codes and the percentage of lost edges. Higher PSNR and lower
flicker and edge loss are preferable. The [full table](../evidence/substitution/quality.csv)
includes linear-light error, contrast, signed edge errors and each
geometry class. The final twelve frames are scored together.

| Signal or method | Pan | Walk |
|---|---:|---:|
| R7 off | 26.505 / 10.863 / 25.42 | 27.011 / 10.952 / 24.67 |
| Input motion | 27.530 / 9.113 / 22.22 | 27.666 / 9.514 / 20.65 |
| Display motion | 27.603 / 8.858 / 21.83 | 27.765 / 9.227 / 20.40 |
| Display motion and depth test | 27.416 / 9.558 / 22.11 | 27.574 / 9.827 / 20.88 |
| Depth test alone | 26.396 / 11.311 / 25.58 | 26.928 / 11.279 / 24.81 |
| Reversed motion | 25.914 / 10.983 / 29.57 | 26.109 / 11.892 / 29.93 |
| Zero motion | 25.644 / 12.111 / 29.80 | 26.244 / 12.326 / 28.69 |
| DLSS | 29.083 / 5.786 / 12.51 | 28.583 / 6.626 / 15.16 |
| FSR4-VK | 29.834 / 5.818 / 14.20 | 29.330 / 6.662 / 15.54 |

Thin wires gained 1.93 and 1.02 dB from display motion. Opaque
surfaces gained 0.55 and 0.51 dB. The carriage gained 0.21 and
0.23 dB and remained well behind both providers. This is the
Cycles class called held. It has its own motion.

### Where the vector matters

The following values are dB gains over R7 off. Interactions are
substantial. Adding the effects of individual switches will mispredict
the result of running them together.

| Replacement | Pan | Walk |
|---|---:|---:|
| Recursive history address alone | +0.292 | +0.267 |
| History address plus fractional compensation | +0.299 | +0.269 |
| Three previous display donor addresses alone | +0.235 | +0.320 |
| All these sample addresses and compensation | +0.398 | +0.456 |
| Current vector throughout, previous estimate retained | +0.697 | +0.412 |
| Previous vector alone at estimated location | +0.075 | +0.090 |
| Both vectors throughout | +1.098 | +0.755 |
| Both rounded to quarter pixels | +1.052 | +0.751 |
| Both rounded to half pixels | +0.922 | +0.663 |
| Both rounded to whole pixels | +0.737 | +0.317 |
| One vector per 2×2 input pixels, quarter steps | +0.989 | +0.667 |
| One vector per 4×4 input pixels, quarter steps | +0.944 | +0.586 |
| One vector per 8×8 input pixels, quarter steps | +0.846 | +0.496 |

The coarse controls give a target for an estimator. They sample
renderer motion at block centers and carry no search error. Correcting
speed alone was valuable only on pan. Forcing the current estimated
velocity onto the preceding step reduced PSNR on both moving paths.
Five post-only changes to the preceding velocity failed to increase
PSNR on either path.

## What survives a common contrast

The [motion table](../evidence/substitution/motion.csv) compares
changes of registered luma error of at least 16 codes per million
valid pairs. It retains raw output, a fit on frames 8–15 and a
same-window fit on 16–23. The following uses the last fit. Each scene
shares the lowest measured gradient across all 20 analyzed methods.
The gradient changes with cohort, including relative to [R7's
earlier comparison](../R7.md). Within each row, the input pixels,
target and scoring mask stay fixed.

| Path | R7 off | Display motion | Input motion | Display motion and depth | DLSS | FSR4-VK |
|---|---:|---:|---:|---:|---:|---:|
| Pan | 70,928 | 49,798 | 51,627 | 51,955 | 25,799 | 26,835 |
| Walk | 66,090 | 51,317 | 52,618 | 53,176 | 27,773 | 27,784 |
| Still | 114 | 112 | 112 | 13,364 | 0.17 | 5.54 |

Display motion closed 47% and 39% of the gap to DLSS on pan and
walk. Even among [unmixed donors](../evidence/substitution/geometry.csv),
where every participating prior sample shares the center's identity,
its raw errors stayed at 29,524 and 31,956 ppm against DLSS at
13,611 and 16,980. Mixed bilinear footprints were worse across all
methods. The walk had 499,595 mixed pairs. R7 off had 309,058 ppm,
display motion 250,985, DLSS 137,525 and FSR4-VK 145,188.

## Check the frame a surface appears

The [exposure table](../evidence/substitution/trail.csv) tracks
errors toward the prior object's color for seven ages. Values below
are percentages with an error of at least 16 codes in that direction.
There were 177,655 newly exposed centers in pan and 345,104 in walk.

| Method | Pan, age 0 / 1 | Walk, age 0 / 1 |
|---|---:|---:|
| R7 off | 17.53 / 5.83 | 10.34 / 4.49 |
| Display motion | 18.66 / 7.37 | 10.66 / 4.64 |
| Display motion and depth | 13.86 / 6.05 | 8.30 / 4.31 |
| Display motion held constant into prior interval | 29.46 / 7.46 | 18.08 / 4.83 |
| DLSS | 11.73 / 6.73 | 8.39 / 4.01 |
| FSR4-VK | 9.52 / 5.91 | 7.43 / 3.32 |

Holding true motion constant made aggregate walk flicker look better
at 9.095, despite substantially worse trails on the reveal frame.
The [depth audit](SUBSTITUTION.md#why-the-depth-check-misses-some-reveals)
shows the other trade-off. One low-resolution depth sample per phase
can come from different surfaces at the same display location. Even
on the static camera, adding the 5% depth check to display motion
dropped PSNR from 31.823 to 30.404 and raised flicker from 0.951 to
5.738.

These are two moving paths and one still camera in a single known
scene. Their pixels and phases are correlated. The interventions apply
only to the final resolve with R7's existing upstream confidence.
The results describe sensitivity to these substitutions. They do not
bound another architecture or predict blind preference.
