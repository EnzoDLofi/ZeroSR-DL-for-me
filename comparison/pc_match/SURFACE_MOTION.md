# Choosing motion where two surfaces meet

AD changes the motion estimate at a split between tiles. In the [nine-path
comparison](VELOCITY_RESULTS.md) AD beats AC on all nine for RGB PSNR and
registered flicker, by **0.016 dB** and **0.022 codes** on average. The
effect is small. Test this alongside the [Adreno AC results](ANDROID_POST.md)
before choosing a mobile build.

[Trial and build pins](evidence/ad/index.json) · [clock measurements](evidence/ad/meter.json)
· [matched conditions](evidence/ad/deltas.csv) · [repeat trials](evidence/ad/transferred.json)

## Decision

At a moving boundary, averaging the four tile estimates can land on neither
surface. AD rescored those four estimates and the interpolated result using
the previous match cost plus a bounded colour error. The error uses two RGB
locations on the opposite corners of a cell, checking the current image
against the same projection phase four accepted inputs ago. A candidate has
to improve the cost by 1.5% plus a small absolute margin to displace the
initial estimate. Larger departures from that estimate attenuate both
subpixel adjustments. A clear improvement over the zero-motion match
discounts up to 35% of the chosen motion's cost when the stationary
alternative is considered. This still allows a zero-motion decision. The
additional comparisons require motion detail and an available earlier cycle.
No game vectors, depth, mask or change to the producer is required.

The [matched interval calculation](camera_delta.py) keeps each camera
path together. Values below are AD minus the named option. Higher PSNR
and lower flicker are preferable. Brackets span the central 95% of
resampled means across the same nine development paths.

| Compared with | PSNR change, dB | Registered flicker change, codes | Paths won, PSNR and flicker |
| --- | ---: | ---: | ---: |
| Zero with motion detail disabled | +0.442 [0.305, 0.602] | −1.006 [−1.267, −0.749] | 9 and 9 |
| RW2 | +0.074 [0.019, 0.163] | −0.099 [−0.169, −0.044] | 8 and 8 |
| AC | +0.016 [0.008, 0.025] | −0.022 [−0.034, −0.010] | 9 and 9 |
| DLSS SR 310.9.16 | −1.142 [−1.701, −0.512] | +3.182 [1.957, 4.315] | 2 and 0 |
| FSR 4.1.1 ML INT8 via FSR4-VK | −1.424 [−2.192, −0.510] | +3.136 [1.963, 4.155] | 2 and 0 |

## Limits

* Including the 14 extra pan conditions as individual observations gives
  AD a 0.030 dB mean gain over AC. PSNR improves in all 23 and flicker
  improves in 22, with a 0.004 code increase on the TAA input. Severe
  errors decrease in 19, averaging 53 fewer per million across the 23.
  The two PSNR wins against each vendor are stationary views.
* [Six earlier paths](evidence/ad/world.csv) gain 0.155 dB on average over
  ordinary accumulation, but the town cut loses 0.067 dB. On the
  [game pilot](evidence/ad/rows.csv) the rate above 32 codes falls from
  897 to 895 per million against AC, or 665 to 659 after split contrast
  matching. The pilot has no independent reference at output resolution.
* On the 720p to 1080p Station timing input the median late dispatch and
  p95 were 2.902 and 2.969 ms for AD. The ordinary path took 1.973 and
  2.023 ms. DLSS took 1.244 and 1.248 ms. FSR4-VK took 2.853 and 2.884 ms.
  Each provider has four runs of twelve late dispatches on the laptop
  RTX 3080. See [timing boundaries](METER.md). Separate AC and AD runs
  have different control costs. Their unpaired timing difference cannot
  establish a speedup.
* The [repeat charts](REPEATS.md) reproduced all 864 displayed pictures
  on the software replay. The post programs change 88 support observations
  relative to RW2 with no change of phase decision. The ordinary variants
  reproduce the original program bytes. All eleven SPIR-V binaries were
  matched against one linked ARM64 compositor. This verifies packaging.
  Mobile cost and gameplay require separate checks.

## Recheck

Use the same toolchain and source inputs as [AC](VELOCITY_RESULTS.md#reproduce).
Substitute `ad` for `ab` in the reconstruction and qualification commands.
The public and instrumented forms are rebuilt separately.

```sh
python3 -B trial_delta.py evidence/rw2 evidence/ad
python3 -B camera_delta.py evidence/rw2 evidence/ad --peer evidence/ac
python3 -B repeat_delta.py evidence/rw2 evidence/ad
```

Both trials name RW2 as their control. The peer calculation verifies both
against that control before differencing their matched results. No reserved
game take entered this study.
