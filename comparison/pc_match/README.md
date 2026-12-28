# Matched ZeroSR PC replay

Run the commands below from the ZeroSR repository root. Use a full
[Neuron+ checkout](https://github.com/daniel-h-0/zerofg-neuron-plus)
beside ZeroSR or set `ZERO_RUNTIME` to its Android source directory.
Source revisions in archived results identify the original experiments.
[Rebuild the frozen control and instrumented replay](rebuild_post.py) using
the matching public commits and the [source differences](baselines).
Game recordings, proprietary SDKs and provider binaries are excluded.

~~~sh
export ZERO_RUNTIME="$(cd ../zerofg-neuron-plus/integration/droiddeck-dev/zerosr && pwd)"
export THOR_JOBS=1
V=comparison/pc_match
python3 -B -m unittest discover -s "$V"
python3 -B "$V/cpu_fixtures.py"
~~~

The older experiments coupled the Halton sequence to texture bias. Keep their scores separate.
For a complete candidate comparison see the [single-run procedure](QUALIFY.md).
The [stabilized post-motion comparison](POST_RESULTS.md) pairs 23 conditions,
the development game pilot, six older paths and a separate resize test.
The [AB and AC comparisons](VELOCITY_RESULTS.md) isolate the primary
camera paths and show how results change on repeating surfaces.
The [Adreno comparison](ANDROID_POST.md) measures the cost of post motion
and compares 1080p readbacks on Turnip and the system driver.
The [repeating pan](REPEATS.md) separates movement by a whole slat
spacing from fixed overlays, real light changes and unwanted variation.
The [public R7 study](R7.md) tracks both motion delivery and losses
on filtered inputs.
The [joint error analysis](longshot/TAILS.md) isolates severe changes
and measures their association with flow error on the public pilot and
supersampled Cycles paths.
The [isolated substitution study](longshot/SUBSTITUTION.md) measures
what changing the post resolve's motion or depth check does on Cycles.
Its [results](longshot/SUBSTITUTION_RESULTS.md) separate recursive
history, previous display donors, precision and the first frame of a reveal.
The [station suite](STATION.md) adds an independent procedural scene, controlled
moving layers, a post-composited HUD and frozen paired reruns.
The [matched walk across input sizes](SCALES.md) includes 540p, 720p,
900p and native AA at 1080p with timing and reproducibility checks.
[Continuous resize and input controls](TRANSITIONS.md) cover in-process
geometry changes, odd ratios, brightness steps and provider jitter queries.
[Fixed and indexed replay checks](PLACEMENT.md) cover upstream filters,
grain, guarded startup placement and the cost of mistimed projection labels.
[Motion and boundary histograms](MOTION_BINS.md) expose the per-size,
per-class and per-phase contributions to spatial and temporal errors.
The [Blender Cycles suite](CYCLES.md) exercises an external engine's
motion and depth passes on moving, occluding 3D meshes.
See the [engine results](CYCLES_RESULTS.md), [three-cycle error and
controller checks](PHASE.md) and [shared counter protocol](METER.md).
Check the [Vulkan transfer and provider validation results](VALIDATION.md)
before interpreting Performance-mode NGX captures.

**The host adapters run actual providers.** Zero uses the workspace Vulkan
compositor and a patched DroidDeck tree. DLSS uses native Linux NGX Super
Resolution. The FSR arm runs AMD's 4.1.1 INT8 model through the independent
[fsr4-vk provider](https://github.com/Astyyyyy/fsr4-vk/tree/b0125ea9798633750f83ebabbc00279bcb49d8dd)
on Vulkan, including NVIDIA GPUs with the required features. Call that arm
**FSR 4.1.1 INT8 compatibility**. The native Windows AMD product, its driver
path, FP8 and later versions remain separate comparisons. An FSR 3 fallback
would invalidate this run.

Use **multiples of eight for both output dimensions** on this pinned
compatibility implementation. Its INT8 working grid rounds up in each axis.
A moving synthetic control at 960×540 showed 0, 1, 3 and 4 rows of drift
from top to bottom. At 956×544, the horizontal drift followed the same pattern.
The same test at 960×544, 960×576, 1280×720 and 1920×1080 showed no vertical
drift. Both the launcher and adapter reject unaligned outputs before dispatch.
Input dimensions may still be odd. All results here use aligned outputs.

## CPU fixture checks

Run the compiled regression cases before a GPU comparison. This builds the
current station, geometry, metrics, recenter and phase programs together in a
temporary directory. The geometry diagnostic and its test must agree on the
visibility and instance checks. A directory from a prior experiment can have
an older binary under the same name.

~~~sh
V=comparison/pc_match
env THOR_JOBS=1 python3 -B "$V/cpu_fixtures.py" --engine
~~~

The [fixture runner](cpu_fixtures.py) selects Mesa software EGL and checks the
reported renderer for every Station and geometry invocation. It rejects missing
renderers and skipped tests. Supply `--mesa PATH` for a nonstandard Mesa EGL
manifest. Omit `--engine` to skip the two Blender CPU suites. These tests need
no vendor runtime, private captures or game launch.

Offscreen OpenGL can select a physical device independently of Vulkan.
Run timed comparisons on an idle GPU and use the same driver for both arms.

## Setup

Use a private directory outside git. Supply installed SDKs and a patched
DroidDeck C++ tree, as for [chain_replay](https://github.com/daniel-h-0/zerofg-neuron-plus/blob/main/integration/droiddeck-dev/zerosr/temporal_bench/README.md).
The scripts never fetch a runtime or change a game, system, profile or driver.
They require Linux, Python 3.11+ with NumPy, C++17 and Vulkan headers with
KHR compute shader derivatives. An NVIDIA GPU for both arms needs Vulkan 1.3,
NGX SR, INT8, FP16, integer dot product, buffer device address, descriptor
buffers and linear-group compute shader derivatives. Choose the device using
`VK_DRIVER_FILES` in the bench process on hybrid systems.

* `NGX` contains `include`, `lib/libnvsdk_ngx.a` and the local
  `DLSS` runtime directory or sibling. Set `DLSS` to the full path of the
  actual `libnvidia-ngx-dlss.so.*` file. See [NVIDIA's SDK](https://github.com/NVIDIA/DLSS)
  and [SR input guide](https://github.com/NVIDIA-RTX/Streamline/blob/main/docs/ProgrammingGuideDLSS.md).
* `FFX` contains `api/include/vk/ffx_api_vk.h` and
  `upscalers/include/ffx_upscale.h` from [FidelityFX SDK 2.4](https://github.com/GPUOpen-LibrariesAndSDKs/FidelityFX-SDK).
  See [AMD's integration guide](https://gpuopen.com/manuals/fsr_sdk/techniques/super-resolution-ml/).
* For the compatibility provider, use a fresh, private `FSR_SRC` clone of
  `https://github.com/Astyyyyy/fsr4-vk` at
  `b0125ea9798633750f83ebabbc00279bcb49d8dd` with its pinned recursive
  submodules. Use a locally supplied `AMD_DLL` from the AMD 4.1.1 SDK,
  `amd_fidelityfx_upscaler_dx12.dll` SHA-256
  `d0dcccc74a43c44ba435b7a369b456e0970d8a4464e4bd683119b374f2c9fb46`.
  `compat.py` checks both pins, runs upstream setup, builds a Linux ELF with
  embedded assets and invokes upstream verification on the selected payloads.
  It writes the matching provenance JSON alongside the library. The replay
  rejects a mismatching hash. Keep these files outside the workspace.

From the worktree root, with all of those absolute paths, `CPP` pointing to
DroidDeck's `app/src/main/cpp` and `WORK` set to a private scratch folder, run

```sh
V=comparison/pc_match
export TMPDIR="$WORK" OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
env THOR_JOBS=2 python3 -B "$V/compat.py" "$FSR_SRC" "$AMD_DLL"
FSR="$FSR_SRC/build/linux/amd_fidelityfx_upscaler_vk.so"
env THOR_JOBS=1 python3 -B "$V/build.py" "$WORK/bin" \
    --ngx "$NGX" --ffx "$FFX" --chain "$CPP" \
    --render "$ZERO_RUNTIME/temporal_bench/render.cpp"
python3 -B "$V/test_clips.py"
python3 -B "$V/test_measure.py" "$WORK/bin"
env THOR_JOBS=1 python3 -B "$V/probe.py" "$WORK/bin" "$WORK/probe" \
    --dlss "$DLSS" --fsr4 "$FSR"
```

Omit unavailable SDK and provider flags in pairs. Each output directory must
be new. To recheck an existing private compatibility build without rebuilding,
use `compat.py --verify-only` with the same clone and DLL.

## Contract and controls

Every clip starts a fresh process. All streams are tightly packed, frame-major,
row zero at the top, little endian. The header of `source.txt` is
`ZERO_PC_1 iw ih ow oh frames fps`, followed by exactly one line per frame
`frame jx jy reset` indexed from zero. The first reset is mandatory.

The private [engine capture](longshot/README.md) also supports a measured
finite camera. See its [paired pilot](longshot/PILOT.md) for an in-game motion test. Use `ZERO_PC_2` and append `near far vertical_fov` to each
label. Distances are positive in a common world unit, with near < far,
and the angle is in radians. Supply reversed finite depth in [0, 1] with
one at the near plane. The FSR descriptor uses these per-frame values and
a finite projection. NGX still consumes reversed depth and motion. The
compositor sees the same two inputs for either camera format.

* `in.rgba` contains 8-bit sRGB code values. The vendors receive exactly those
  values widened to FP16. The host quantizes each output to RGBA8 once. Judge
  RGB only, since the provider output alpha is undefined.
* The label is **image displacement** in render pixels, positive right and
  down. Render rays sample `pixelCenter - label`. `ledger.txt` contains
  `frame phase jx jy` and goes only to the compositor. Its supported shifted
  sequence is the shipping four-step rotated grid. Integrated arms also
  support Halton bases 2 and 3, period `ceil(8 * (ow / iw)^2)`.
* Only the integrated vendors get `motion.rg16f` (previous minus current
  projected position in input pixels with jitter excluded), `depth.r32f`
  (reversed infinite, 0.05 m divided by distance along the view axis),
  1×1 unit exposure, frame interval and optional `reactive.r8` (FFX reactive
  or NGX bias-current-color). The diagnostic flags `flat-depth`,
  `zero-motion`, `neither`, `unmasked` and `opposite` each change only the
  named signals at dispatch. The shared buffers stay unchanged.
* `probe.py` runs a deterministic step, patch and sinusoid chart. It requires
  a byte-identical repeat, lower error with the correct jitter sign,
  reasonable flat-color recovery and a real Zero accumulator dispatch. It
  records GPU identity, provider, binary hashes, NGX settings and timings.
  NGX checks SR availability, feature creation, evaluation and executable
  mapping against the selected file. FFX must report version ID
  `0xf5a5ca1f01001001`, original INT8 shaders, the exact profile, sRGB
  endpoints, disabled RCAS and all 12 model passes in every traced dispatch.
  The runtime traces a subset of frames. Each API return and output size
  is checked over the entire clip.
* Timestamps bracket reconstruction commands on the device. They exclude
  loading, readbacks, host bookkeeping, most transfers and any game, display
  or NPU work. The shared laptop is a quality test bed. Its timings cannot
  establish handheld throughput, latency or power.

The chart is an integration check. Its error is never evidence of parity.

## Matched 3D run

Use the [protocol](PROTOCOL.md) and a renderer that supports `inputs=1`.
`TEXTURES` is the parent of six different procedural texture sets `tex0`
through `tex5`. Use one set per trajectory, and keep the files identical
across reruns. See [the companion renderer](https://github.com/daniel-h-0/zerofg-neuron-plus/blob/main/integration/droiddeck-dev/zerosr/temporal_bench/README.md)
for texture generation. The first full run used the existing ratio study
texture sets. These are development scenes.

```sh
env THOR_JOBS=1 python3 -B "$V/suite.py" \
    "$WORK/bin" "$TEXTURES" "$WORK/paired" --dlss "$DLSS" --fsr4 "$FSR" --retain town-pan
env THOR_JOBS=1 python3 -B "$V/suite.py" \
    "$WORK/bin" "$TEXTURES" "$WORK/controls" --dlss "$DLSS" --fsr4 "$FSR" \
    --cases pan-540 pan-odd pan-near pan-switch pan-native-lod pan-amd-lod pan-hidden pan-shifted pan-blink
```

`run.py` takes one trajectory. It fixes time, world, pose and exposure
across all arms. Input texture `--bias` may be a number, `native`
(`log2(iw/ow)`) or `amd` (`log2(iw/ow)-1`). Truth uses zero bias throughout.
`native` in the results is four-sample native-resolution AA. The other arms
use 16 samples per target pixel by default **only for their common truth**.
`--repeat-truth` additionally renders it for each input and rejects any
hash difference, including flow and surface identities. The code checks
the linear to sRGB round trip at regularly spaced samples and checks every
output size. All timelines, including cold frames and explicit reset points,
are kept. The 3D renderer emits actual engine buffers for the vendor arms.
The Zero replay accepts only the shared colors and image-shift labels.

`zero-current` is a host diagnostic. It runs the Zero chain in spatial mode,
then samples that picture at the known shifted coordinate with separable
Catmull–Rom interpolation. Recorded GPU microseconds exclude that CPU
operation. `zero-accum` uses the actual phase detector, lock and fallbacks.
`--resize` changes the input size at `--change`, rendering both segments at
their original times, with fresh processes at the boundary for every arm.
The integrated vendors also get the engine's reset at a camera cut. The
compositor must recognize that discontinuity itself.

A run writes `report.json`, frame-by-frame sufficient statistics in JSONL
and the provider traces. It only marks the report complete after the last
arm. A fresh private temporary directory holds raw frames during scoring.
Use `--retain truth zero-accum dlss-rgss fsr4-rgss` on one run for full-size
display streams and linear truth. Each retained 24-frame 1080p RGBA8
stream costs 190 MiB. The linear target adds 285 MiB. Plan for several GiB
of temporary storage even when retaining nothing.

To compare a later Zero build against exactly the same 3D input, rebuild in
a new bin directory and run

```sh
env THOR_JOBS=1 python3 -B "$V/suite.py" \
    "$WORK/new-bin" "$TEXTURES" "$WORK/replay" --previous "$WORK/paired"
```

This reruns only the Zero arms. A changed texture, reference, motion field,
source RGB, label, depth or mask fails the replay. The initial full run on
the six paths additionally ablates vendor inputs on forest-walk and town-pan.
If the original report directory is gone, use
`--previous "$V/evidence/world/provenance.json"` for these paths or supply
a compact index from `summarize.py`. The suite selects the case by name.
For a direct `run.py` invocation also pass `--previous-case town-pan`
(or the matching case). The stored hash still identifies the original full
report. Original textures and matching renderer binaries remain necessary.

### Reading the score

* RGB MAE, RGB PSNR, luma RMSE and severe pixels per million are displayed
  values in 8-bit codes. Linear RMSE decodes displayed RGB via sRGB and
  compares it with the actual linear target before display quantization.
  `worst32` records frame, mean RGB error and top-left coordinates of the
  worst complete nonoverlapping 32×32 tile.
* Let `h` be luma minus the mean of the four cardinal neighbors, with
  clamped borders. `detail` is the projection of output h onto target h,
  and `hf_ratio` their RMS ratio. Bright and dark edges have target h
  ≥12 and ≤−12 respectively. Signed errors are output minus reference on
  these pixels. `lost_fraction` counts those retaining less than a quarter
  of the signed target detail, including reversed edges.
* The contrast diagnostic rescales the output high-frequency component
  once per window and class by the reciprocal RMS ratio. It reports the
  resulting high-frequency and luma RMSE before clipping. It is an analytic
  normalization using the reference. It neither sharpens the pictures shown
  for review nor selects a setting for the product. `match_gain` exposes
  large adjustments. Zero energy produces null metrics.
* `flicker` is the RMS change in displayed luma error, bilinearly sampling
  previous error along true backward motion. The nearest reference class
  and instance must agree. Cuts, resets and invalid footprints contribute
  no temporal pairs. `tracked` gives the denominator.
* An exposure is a background sample (sky, opaque or live) reprojecting to
  foliage, wire, actor or held geometry with at least 16 codes of luma
  separation. Track up to age six using the same surface. `directed_error`
  is positive toward the previous occluder. `old_color_fraction` counts
  those at least 16 codes in that direction. Counts change with visibility,
  so this is a conditional age curve, never a count of independent trials.
* The whole clip and a predeclared frame window are both scored. The
  default window starts at frame 12, including any later cut or reset.
  A surviving lock detector report is part of the result. A high average
  does not excuse a visible recurring failure.

### Cold and size-step control

[Frame-level baseline](evidence/step.csv) and
[paired input identities](evidence/step-baseline.json) use the original 3D
renderer with a town pan and shifted HUD. The 3D texture set was the existing
`staging/zero-next/tau1221/tex`. The 20 pictures target 1280×720 at 30 fps.
Input changes from 640×360 to 857×483 at frame 8. The world timeline continues,
but every provider starts again with an empty history. For the baseline Zero
controller the first locked pictures are 7 and 15. The CSV's `locked` flag
marks a dispatch on that picture. It is derived from the difference between
consecutive compositor counts and resets with the process.

```sh
env THOR_JOBS=1 python3 -B "$V/step.py" \
    "$WORK/bin" "$TAU" "$WORK/original" --dlss "$DLSS" --fsr4 "$FSR"
env THOR_JOBS=1 python3 -B "$V/step.py" \
    "$WORK/new-bin" "$TAU" "$WORK/new" --previous "$V/evidence/step-baseline.json" --recenter
```

The second command repeats only the Zero controls. The explicit
`--recenter` switch requests `recenter=1` on the temporal arm and requires
a compatible header at build time. Omit it for an ordinary paired rerun.
The unmodified baseline reproduced all three Zero output hashes in a fresh
directory. For another HUD mode pass the same `--hud` option to both commands
and give the second command that first run's `step-baseline.json`.

## Blind motion review

Retain the three RGSS outputs on one clip, then encode a private review set
with FFmpeg. The decoder re-hashes every RGB byte before the page is written.

```sh
env THOR_JOBS=1 python3 -B "$V/review.py" \
    "$WORK/paired/town-pan" "$WORK/blind"
```

Both raw `.rgba` and [losslessly packed](PHASE.md) `.rgba.zst` streams
work for these tests. The viewer builder checks archive hashes when
recorded, verifies each uncompressed digest and checks the decoded RGB
before writing the index. Use private scratch on Linux with `zstd` for
packed captures.

Open `blind/index.html` locally. Keep `blind-key.json` outside the review
directory until choices have been saved. The three pairings and their sides
are randomized. The page preloads the current pair at full RGB resolution,
loops at the source frame rate, allows synchronized full A/B or split views
and records skipped frame counts alongside local choices. Each side
must play through in full without skipping before voting unlocks. Any
interrupted pass repeats at the next loop. The optional issue controls
record shimmer, lost detail, trails, broken edges and HUD noise by side.
Check actual pixels at 1× and repeat with an unloaded display path if
frames skip. The
loop boundary is a replay restart. Use the separate key for analysis only
after an observer has completed all three comparisons. The key contains the
random seed if the exact order must be generated again.

For a blinded Zero-to-Zero comparison, keep the baseline and candidate
`zero-accum` files and pass `--candidate "$WORK/new/town-pan"`. The candidate
must have run with `--previous` against this exact baseline report. The
builder verifies both complete streams plus the reference and RGSS inputs,
then presents just that pair. A fresh key stays outside each package. The
downloaded choices identify their package without exposing the arm names.

After recording a viewing, match the actual downloaded filename to `CHOICES`.
Run `python3 -B "$V/ballot.py" "$WORK/blind-key.json" "$CHOICES"` locally.
It checks the review ID, order, completion and playback counters and decodes
which arm was chosen. Treat any `repeat_viewing` result as a playback issue.
A clean counter alone cannot verify scanout or human attention.

The 24-frame 1080p town-pan review pack round-tripped all 72 RGB frames.
A headless Firefox functional check exercised playback, frame stepping, A/B,
split and local choice export on all pairs. A second isolated Firefox
test used six pairs of 1152×648 synthetic sequences at 60 fps. One
skipped frame triggered a retry. Every pair completed both passes and
recorded the simulated issue selections. These tests measure playback.
Human preferences require an observer.

## Evidence tables

Use the [retention map](RETAINED.md) to check the original private files,
find the blind packages and replay a new Zero controller against the
frozen inputs. The index also covers the private attachment checks.

After a complete main suite and its controls, run

```sh
python3 -B "$V/test_report.py"
python3 -B "$V/summarize.py" "$WORK/tables" "$WORK/paired" "$WORK/controls" --primary
```

This rejects incomplete cases and duplicate scenarios. The primary table
requires the predeclared six paths, settings and one build. Its differences
are Zero accumulation minus the named comparator. It resamples whole clips
as described in the [measured report](RESULTS.md). New case names or
Zero-only replays can be summarized separately without `--primary`.
