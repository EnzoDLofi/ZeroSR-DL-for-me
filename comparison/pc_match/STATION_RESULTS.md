# A second 3D comparison · 27 December 2026 UTC

**Zero nearly caught both integrated upscalers at rest. Camera motion still
exposed unstable edges and loss of fine structure.** A slow pan remained
difficult after separately removing the HUD, moving train and foliage
animation. This is a useful place to test a better registration strategy
without adding engine motion to the post-process. A separate
[visibility diagnostic](ORACLE.md#station-wave-0) measures where the
source samples actually landed and which ones stayed visible.

[Wave 0](STATION.md) contains six new camera paths and fourteen controls in
one procedural environment. The [first study](RESULTS.md) used other scenes.
Keep the two studies separate. Station uses the matched host Grid Any GPU
chain at workspace `160ba1a0` with zero requested sharpening and the ordinary
lock policy. The [build and capture index](evidence/station/provenance.json)
binds the Zero executable beginning `71265aba6c8b52be` to this result.

The PC used an RTX 3080 Laptop GPU, driver 620.85.02, native Linux NGX DLSS
SR 310.9.16 and [FSR 4.1.1 INT8 compatibility](PROBE.md) through the
independent Vulkan port. The compatibility figures apply to this specific
model and provider. A stock Radeon run and actual handheld gameplay remain
separate tests.

## Six primary paths

Each clip contains 24 frames at 30 fps. Inputs are 1280×720, output 1920×1080.
Each frame has an independent 256-sample linear-light target. The table
averages frames 12–23 within a clip and gives the six paths equal weight.
The three rotated-grid arms share the same quantized color stream. Only the
integrated arms receive engine motion, depth, reactive coverage, exposure
and explicit camera cuts. All use zero input LOD bias for these paths.

| Reconstruction | RGB MAE ↓ | PSNR dB ↑ | Flicker ↓ | Severe ppm ↓ | Lost edges % ↓ |
|---|---:|---:|---:|---:|---:|
| Four-sample native | 0.943 | 36.41 | 3.57 | 681 | 1.9 |
| Centered Zero spatial | 2.984 | 28.46 | 8.03 | 8,967 | 29.0 |
| Shifted Zero spatial, current image recentered | 3.126 | 28.53 | 10.83 | 7,955 | 27.6 |
| Shifted Zero accumulation | 2.702 | 29.73 | 8.57 | 6,350 | 19.9 |
| DLSS rotated grid | 2.521 | 31.30 | 4.45 | 2,723 | 11.6 |
| FSR INT8 rotated grid | 2.320 | 31.54 | 4.49 | 3,007 | 12.4 |
| DLSS Halton | 2.481 | 31.50 | 4.45 | 2,601 | 11.1 |
| FSR INT8 Halton | 2.292 | 31.73 | 4.44 | 2,857 | 11.8 |

[Definitions](README.md#reading-the-score) and [all results](evidence/station/quality.csv).
Flicker is the RMS change in displayed luma error after motion registration.
A lost edge retains less than a quarter of its signed reference detail.
Equalizing high-frequency RMS analytically left Zero at 8.52 luma RMSE
versus 6.75 and 6.73 for the integrated rotated-grid arms.

Each cell below gives **PSNR / flicker**.

| Camera | Centered Zero | Shifted Zero accumulation | DLSS rotated grid | FSR INT8 rotated grid |
|---|---:|---:|---:|---:|
| Still | 28.07 / 0.00 | 33.65 / 1.82 | 34.08 / 0.53 | 33.35 / 0.64 |
| Pan | 27.72 / 8.16 | 28.21 / 11.02 | 30.85 / 4.25 | 30.71 / 5.15 |
| Walk | 28.31 / 10.84 | 28.43 / 10.13 | 30.35 / 5.39 | 31.25 / 5.09 |
| Turn | 29.32 / 9.68 | 29.50 / 9.35 | 31.58 / 5.63 | 32.37 / 5.00 |
| Brake | 27.87 / 9.61 | 28.86 / 9.88 | 30.90 / 4.06 | 30.69 / 4.59 |
| Cut | 29.49 / 9.87 | 29.71 / 9.25 | 30.03 / 6.80 | 30.86 / 6.45 |

Accumulation beat centered Zero on PSNR on all six paths. The mean increase
was 1.26 dB, of which 0.93 dB came from the single still path. Mean flicker
increased 0.54 codes against centered Zero, with improvements on walk, turn
and cut. Against DLSS it increased 4.13 codes (empirical whole-path bootstrap
95% interval 2.64 to 5.60), and against INT8 by 4.09 (2.74 to 5.26).
These [paired differences](evidence/station/paired.csv) are descriptive
for this small scene family.

## What to investigate

* **Wires.** Mean registered wire flicker across the six [class tables](evidence/station/classes.csv)
  was 25.05 for Zero accumulation, 9.45 for DLSS and 13.05 for INT8.
  Centered Zero gave 23.91. For foliage the three rotated-grid values were
  5.73, 3.94 and 3.77. For the four populated HUD rows they were 9.13,
  5.12 and 5.35, with centered Zero at 2.72. Evaluate stable foregrounds
  separately from newly exposed background.
* **Cold start and cuts.** Each Zero run counted 17 locked pictures out
  of 24. On still geometry its [first seven frames](evidence/station/windows.csv)
  averaged 25.92 dB before lock, rising to 29.91 over the next five and
  33.65 for frames 12–23. On the cut at frame 12 the detector remained
  locked. That single frame scored 29.35 dB versus 28.70 and 29.41
  for the two integrated arms. For frames 16–23 the scores were 29.77,
  30.40 and 31.11. An explicit reset at frame 12 reached both vendors.
* **Old-color trails.** Mean fraction of surviving [exposure samples](evidence/station/exposure.csv)
  shifted at least 16 luma codes toward an earlier occluder was 6.70%,
  12.56% and 8.14% at the reveal, 2.93%, 3.08% and 2.42% at age three,
  then 2.41%, 2.28% and 1.59% at age six. These are conditional fractions
  over five populated paths. The denominator changes as tracks disappear.

## Pan controls

Removing the HUD gave 10.97 flicker for shifted Zero, 4.21 for DLSS and
5.11 for INT8. Compositing the same HUD after every method gave 10.96,
4.20 and 5.10. With the fixed HUD but no tram or wind the numbers were
10.62, 3.69 and 4.87. Neither change removed the gap.

On the original pan, the integrated arms fell to 27.43 and 28.23 dB with
zero motion, with flicker rising to 9.35 and 10.66. Flat depth alone
gave 29.31 and 29.88 dB. Turning off the reactive mask barely changed these
scores. The moving-camera benefit from correct motion makes a post-only
estimate worth testing. This experiment supplied no motion to Zero.

Grain raised Zero flicker to 14.36. A two-by-two area input reduced it to
6.96, with PSNR increasing to 30.86. An upstream temporal prefilter reduced
flicker to 6.48 but yielded only 28.60 dB. The integrated arms on area
input still reached 31.11 and 31.73 dB with flicker below 3.9. Stronger
negative input bias reduced Zero to 28.17 and 28.00 dB and increased
flicker. Each control changes one setting and stays out of the primary mean.

## Repeatability and limits

A full rerender reproduced the sources on all six paths and every target
file on five. On the first pan capture the linear half-float target differed
from the other renders and controls, even though its displayed reference,
motion, coverage, classes and instances were byte-identical. We replayed all
18 arms for that path against the repeatable target. The input and target
hash checks determined which capture to use before evaluating the rerun.
The [redraw comparison](evidence/station/redraw.json) preserves both report
hashes, the differing linear target hashes and scores for every changed arm.

All Zero, native and DLSS images repeated exactly. Four compatibility
outputs changed, including 30.722 to 30.714 dB on the primary pan. The
provider settings, model trace, inputs and binaries were identical. Three
additional independent [source-identical repeats](evidence/station/repeats.csv)
matched the replacement primary pan for all three methods. Compared with the
first compatibility output, 6,338,555 of 49,766,400 pixels changed in RGB,
mean change 0.122 codes, maximum 105, 115 pixels changing by at least 64.
The cause remains unresolved. Judge small differences accordingly.

The anonymous motion viewer was checked for complete lossless playback
and local ballot export. There were no human preference votes. The shared
GPU had competing work. Across the six paths, median per-clip dispatch
medians were 4.16 ms, 4.04 ms and 9.47 ms. Individual medians ranged from
1.64–5.35, 1.33–5.22 and 2.43–12.05 ms. The [timestamp data](evidence/station/timing.csv)
cover GPU dispatch only. Scheduling, queues, presentation, input latency,
handheld power and a quiet-machine ranking are all outside that measurement.
