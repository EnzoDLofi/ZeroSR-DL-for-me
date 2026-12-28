# Matched ZeroSR PC comparison · 27 December 2026 UTC

The later [station results](STATION_RESULTS.md) repeat the comparison with
independent geometry and a 256-sample reference. Keep its averages separate.

**The clearest gap is motion stability.** Shifted Zero kept more reference-aligned
high-frequency detail on average. On every one of the six 3D camera paths it
also had more registered temporal error than either integrated arm. Severe
errors were more frequent. Parity remains unproven.

The [provider checks](PROBE.md) passed on the local RTX 3080 Laptop GPU.
**FSR 4.1.1 INT8 compatibility** in this report means AMD's model running
through the independent fsr4-vk Vulkan provider. These results do not
qualify stock AMD hardware, the native Windows driver path or an FP8
version. The NVIDIA arm is native Linux NGX DLSS Super Resolution
310.9.16, with the runtime's preset and quality mode chosen for the ratio.

## Six 3D paths

Equal-weighted means over forest walk, town pan, forest turn, mixed strafe,
scrub stop/start and town cut. Each clip has 24 frames at 30 fps. The table
uses frames 12–23, including the cut. Inputs were 1280×720 at zero texture
bias targeting 1920×1080, with no requested sharpening. The common target
is 16-sample linear-light AA. The native control uses four samples.
All non-native arms share the scene and times. The three rotated-grid arms
receive identical 8-bit colors. Only the integrated vendors receive engine
motion, depth, reactive coverage, cut signals and exposure. The Zero arm
uses the actual Grid Any GPU chain from workspace baseline `806edb4c`.

| Arm | RGB MAE ↓ | PSNR dB ↑ | Linear RMSE ↓ | Registered flicker ↓ | Aligned detail | Severe ppm ↓ |
|---|---:|---:|---:|---:|---:|---:|
| Four-sample native | 0.768 | 39.85 | .0085 | 2.39 | 1.039 | 46 |
| Centered Zero spatial | 3.077 | 30.91 | .0257 | 5.70 | .456 | 4,860 |
| Shifted Zero spatial, current picture recentered | 3.136 | 30.82 | .0261 | 6.42 | .377 | 4,342 |
| Shifted Zero accumulation | 2.946 | 31.54 | .0247 | 5.48 | .474 | 4,125 |
| DLSS rotated grid | 3.082 | 31.50 | .0251 | 3.88 | .426 | 2,758 |
| FSR INT8 rotated grid | 2.813 | 32.09 | .0236 | 3.88 | .430 | 2,840 |
| DLSS Halton | 3.078 | 31.48 | .0251 | 3.87 | .427 | 2,779 |
| FSR INT8 Halton | 2.814 | 32.07 | .0236 | 3.87 | .428 | 2,845 |

The centered and current-picture controls each lost to accumulation on
MAE and PSNR on all six paths. The mean improvement against centered was
0.625 dB. Every Zero accumulation run recorded 17 locked pictures including
the cold start. At the first seven positions of the 720p display smoke
test, full Zero output was byte-identical to uncorrected shifted spatial
output. See the separate [context reset diagnostic](evidence/step.csv).
In an actual continuous profile, the layer can deliberately leave one or
more post-resize inputs centered. The fixture forces a shifted image at each
position to expose what the compositor does while reacquiring.

### What the averages conceal

* On PSNR Zero lost to DLSS on four paths and to the compatibility model
  on five. The town cut contributed a 1.76 dB lead against DLSS, large
  enough to offset the deficits on other paths. On the fast forest turn
  Zero was at 26.85 dB and 8.24 codes of registered flicker. DLSS achieved
  27.52 and 5.10, INT8 27.79 and 5.11.
* Mean Zero minus DLSS flicker was +1.60 codes (empirical clip bootstrap
  95% interval +1.05 to +2.29). Against INT8 it was +1.59 (+1.08 to +2.27).
  Severe errors also increased by 1,366 and 1,285 pixels per million.
  These intervals enumerate all 46,656 ways to resample six entire camera
  paths with replacement. They describe this small reused world family.
  They cannot quantify uncertainty across games or observers.
* Mean wire flicker among populated classes was 11.24 for Zero, 6.88 for
  DLSS and 6.75 for INT8. Foliage gave 9.99, 6.28 and 6.51. Visible HUD
  gave 10.05, 7.12 and 7.15. This makes wires, foliage and overlays useful
  targets for stability work. Maintain separate sharpness checks. The
  average raw high-frequency RMS ratios were .769, .666 and .653. The
  analytic contrast control still gave higher luma RMSE for Zero at 7.18
  against 6.86 and 6.63.
* A class-based exposure measurement tells a different story. The mean
  fraction of surviving samples displaced ≥16 codes toward an old
  occluder at age three was 2.90% for Zero, 4.38% for DLSS and 3.10% for
  INT8. These tails use changing denominators. They do not establish a
  general ghosting preference.

## Independent controls

On the original town pan, removing true motion lowered DLSS PSNR from
35.18 to 31.53 and INT8 from 36.16 to 33.56. On the moving forest the
costs were 1.10 and 1.09 dB. Replacing depth alone with a plane had little
effect on town pan but cost 0.73 and 0.44 dB on forest walk. The unmasked
controls had the same rounded PSNR on these two clips. A motion or depth
ablation of an integrated algorithm does not emulate a trained post-only
reconstructor.

The resolution and bias controls kept the same town-pan target. At fixed
render size and time, changing input mip selection also changes alpha tests.
The visibility, depth and motion of a leaf can therefore change along with
its color. The renderer recomputes matching input buffers. The reference
and projection shifts stay fixed.

| Input and bias | Zero dB | DLSS dB | INT8 dB | Zero flicker | DLSS flicker | INT8 flicker |
|---|---:|---:|---:|---:|---:|---:|
| 960×540, 0 | 32.56 | 34.60 | 33.78 | 4.40 | 2.27 | 2.46 |
| 1201×675, 0 | 34.55 | 34.61 | 35.65 | 3.92 | 2.15 | 2.28 |
| 1280×720, 0 | 35.25 | 35.18 | 36.16 | 3.74 | 2.09 | 2.23 |
| 1856×1044, 0 | 38.31 | 37.85 | 38.83 | 2.96 | 1.70 | 1.89 |
| 1280×720, −0.585 | 34.97 | 36.02 | 37.05 | 4.21 | 1.98 | 2.21 |
| 1280×720, −1.585 | 32.98 | 35.74 | 36.26 | 5.57 | 2.02 | 2.30 |

The negative bias that helped both integrated products on this path made
Zero less stable. Keep bias independently controlled in future tests.

Fixed, hidden, fully jittered and blinking overlays produced Zero flicker of
3.74, 3.56, 3.59 and 3.80 respectively. On the moving 960×540 → 1280×720
input change at frame 12, the common post-reset window gave 33.37 dB for
Zero, 34.98 for DLSS and 35.87 for INT8. The first seven newly shifted
pictures reach the compositor before its initial history lock. Treat this as
a forced reacquisition control. The test starts a new context at the same
camera instant on each arm and makes no claim about uninterrupted resize
support or device behavior.

## Scope and reproduction

Use the [commands and metric definitions](README.md) and the
[predeclared protocol](PROTOCOL.md). These are short, deterministic
development-world clips and a single desktop GPU. The blind pack was
generated and its controls exercised. No human votes or held-out game
preferences were collected. The host ran concurrent work. The median of
the six per-clip reconstruction medians was 2.03 ms Zero, 1.19 ms NGX,
5.07 ms INT8 compatibility. The last ranged from 2.43 to 9.28 ms, a
large enough spread to preclude a stable performance ranking. These
numbers exclude the display, game, NPU and normal system integration.

The [quality table](evidence/world/quality.csv) includes both time windows.
[Per-class scores](evidence/world/classes.csv),
[exposure curves](evidence/world/exposure.csv),
[paired differences](evidence/world/paired.csv) and
[separate timing](evidence/world/timing.csv) use the same capture IDs.
[Provenance](evidence/world/provenance.json) records file hashes, settings,
runtime identities and shader checks without redistributing the runtimes.
The samples were generated with the companion integrated-input 3D renderer
(source SHA-256 `2a428a24b591534b060f2f92b515fe21cdfb88fdc98aa5660a78fc5609469535`).
A new controller can be evaluated against the original source hashes
before drawing conclusions from a different world or clock.
