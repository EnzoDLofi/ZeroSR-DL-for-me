# Where better motion helps ZeroSR

See the [measured effects](SUBSTITUTION_RESULTS.md) of changing
motion precision, sample locations and the depth test.

This desktop diagnostic inserts renderer data at the last R7 post-motion
resolve. The [ordinary worker](../QUALIFY.md) stays isolated on just
color and the jitter ledger. All runs use the same registered [Cycles
captures](../CYCLES_RESULTS.md). These three paths share one environment.
They have 24 frames each at 30 fps, 768×432 RGSS4 input and 1152×648
display. The reference averages 16 samples in linear light.

## Which signal changes

Each modified worker starts from the same controller, frame count and
output grid. The first ten frames use ordinary placement and lock.
Only the last 14 enhanced frames can use the diagnostic buffer. The
upstream tile search, phase estimator, confidence, history length,
screen classifier and camera fit stay untouched. The frame count does
not measure how many pixels trusted the replacement.

* **motion** replaces F at each display pixel and the previous vector
  at the nearest projected display center with Cycles RG16F backward
  motion. These vectors exclude jitter and use output-pixel units.
  All downstream uses of F change together. The third previous
  position still extrapolates the second vector once.
* **render** instead looks up the integrated providers' RG16F motion
  at the active jittered input sample, rescaled per axis. The previous
  input uses its own jitter. Pixels outside the stored fields clamp
  to the border. Both substitutions are limited by quantization,
  occlusion and sampling. Display motion is a privileged reference.
* **depth** rejects accumulated support and moving and still refinements
  when current and reprojected prior reversed depth differ by over 5%
  of the larger value. The input supplies both depths at their own
  sample positions. The projected coordinate follows the chosen F.
  **both** adds this test to display motion. **render-depth** adds it
  to input motion. True depth here means the stored input depth. This
  simple rule can reject valid samples on moving or grazing surfaces.
  It uses no object identifiers, visibility labels or corrected prior
  depth model. The depth result is specific to this rule.
* **m4** changes only the single recursive history sample address.
  **m4-fract** also uses the corresponding fractional offset to
  compensate bilinear resampling. **donors** changes the positions of
  q1, q2 and q3 in the display refinement only. Its entry test, motion
  features and mismatch confidence see estimated motion. **m4-donors**
  changes both addresses, and **sampling** includes the fractional
  compensation too.
* **quarter**, **half** and **whole** round each component of both
  display vectors to the nearest multiple of the specified output
  pixel step, ties to even. **block2**, **block4** and **block8**
  fetch one vector at the center of an aligned 2×2, 4×4 or 8×8 block
  in unshifted input units. An even display span breaks ties down and
  right. The **-quarter** variants combine both restrictions. This is
  a test of coarse sampling with known vectors. An estimator can still
  choose the wrong surface or miss motion.

### Decision and history checks

| Arm | Exact replacement within the post shader |
|---|---|
| speed | Squared speed throughout, keeping directions estimated |
| base-speed | Squared speed through the recursive reconstruction only |
| enter | Post refinement entry above 0.5 output pixel per frame |
| settled | Stationary four-sample eligibility term only |
| mismatch | Difference of current and projected previous input-unit velocities |
| features | Gradient drift in the base network and squared speed in the display network |
| deflicker | Squared speed limiting the display blend |
| current-flow | Current F everywhere, retaining the estimated previous field |
| prior-flow | Previous vector at the estimated projected position |
| constant-flow | Current F everywhere, reusing it for the preceding interval |
| enter-donors | Entry and the three display donor addresses |
| enter-sampling | Entry, recursive and display addresses and fractional compensation |
| constant-donors | Entry and display addresses using the current vector at constant velocity |

The five **estimated** controls receive no engine fields. **estimated-constant**
uses the current estimate for the prior vector too. **estimated-nearest** replaces
bilinear prior vector sampling with nearest. **estimated-clamp** blends the prior
estimate toward the current one as disagreement grows from 0.24 to 1.75
input pixels. **estimated-trust** forces zero mismatch. **estimated-donors** keeps estimated
mismatch but uses constant velocity for q2 and q3.

## Controls and reproducibility

Use the [public qualification](../QUALIFY.md) directories. BIN contains
the matching fixed worker and metric. CPP is the private patched
DroidDeck C++ directory. The initial R7 study used source 309b9d3c and
the Linux shader tools from NDK 28.2.13676358. Use direct local paths.
Allocate up to 3 GiB of temporary space and a fresh private output
directory beside the comparison. Use a local validation layer and omit
the final option if the system Vulkan loader already supplies it.

~~~sh
env THOR_JOBS=1 nice -n 8 python3 -Bu \
    "$V/longshot/substitution.py" "$ROOT" "$OUT" "$STUDY" \
    --bin "$BIN" --src "$ZERO_ROOT" --chain "$CPP" --tools "$SHADER_TOOLS" \
    --receipt "$RECEIPT" --validator "$LAYER_ROOT/usr"
~~~

The run verifies the public receipt and rebuilds the exact worker
before changing a temporary source copy. The recompilation of the
original post shader must reproduce the embedded SPIR-V. The modified
source adds one read-only storage buffer on a private descriptor set.
Both shader versions pass SPIR-V validation. The probe refuses Android,
live replay and dynamic driver builds. The ordinary product sources
and binaries are never modified. The network-isolated worker mounts
only the explicitly selected geometry fields alongside the ordinary
inputs. Reference colors and labels used for scoring remain outside it.

1. **control** must reproduce the sealed public stream and scores.
   **off** runs the new descriptor layout with the original shader.
   Its entire stream must match control. **dormant** runs the augmented
   shader with every override disabled. Count differences separately.
   Reject more than 100 changed RGB pixels across all 24 frames, any
   channel difference above one code or any alpha difference.
2. **flat** feeds a zero-filled depth field. It must reproduce motion
   alone byte for byte. **opposite** reverses motion. **zero-motion**
   supplies zero vectors. Both must differ from ordinary output and
   true motion on each moving camera. Every run must preserve lock
   history, phase decisions, number of enhanced sources and all pixels
   before the enhanced window.
3. Three extra pan runs enable the Khronos validation layer and request
   synchronization checks. Verify layer activation from the device
   call stack, reject validation errors and require repeated pixels
   for off, both and render-depth. No timing in this test supports a
   performance or energy claim.
4. The independent CPU scorer checks the centered geometry, raw pair
   counts and error changes. Read the geometry and [contrast](SPLIT.md)
   tables alongside quality. Disjoint shots, an observer study and a
   device benchmark remain separate milestones.

## Why the depth check misses some reveals

Use the [CPU visibility audit](depth_guard.py) to inspect
[five thresholds](../evidence/substitution/visibility.csv) without
rerunning a shader. The last two arguments take optional R7
motion readbacks from the [independent flow check](TAILS.md). Each
must match its published state hash. The program verifies the source
streams and consumes no candidate pictures. It requires the same
tracked and newly exposed counts as the original C++ scorer.

~~~sh
env THOR_JOBS=1 nice -n 8 python3 -B \
    "$V/longshot/depth_guard.py" "$ROOT/cycles-v2" "$PRIVATE/visibility.csv" \
    --pan "$PAN_STATE" --walk "$WALK_STATE"
~~~

During frames 12–23 a tracked sample has a prior nearest center with
the same material class and object. A strong reveal is a background
center previously covered by another object with a target luma gap of
at least 16 sRGB codes. Reveals are a subset of changed identities.
Counts for projected centers outside the prior frame are separate.
The denominator includes every such center, independent of a shader's
history age, content confidence or display weight. These are predictions
of the coordinate and depth rule in float32. They cannot say how many
decisions changed the displayed byte.

| Motion for the 5% test | Strong reveals rejected, pan / walk | Same surface rejected, pan / walk |
|---|---:|---:|
| Estimated by R7 | 22.3% / 17.8% | 2.21% / 3.18% |
| Renderer display grid | 74.9% / 84.8% | 1.64% / 1.79% |
| Renderer input grid | 79.0% / 86.8% | 1.48% / 1.57% |

With no camera or object motion, the test still rejects 214,797 of
8,936,364 same-surface samples. Successive jitter phases can make a
nearest low-resolution depth sample land on different surfaces even
when the corresponding display center remains on the same object.
Raising the threshold to 10% still sacrifices 1.73% of those static
samples and detects just 35.3% and 32.7% of strong reveals even with
true display motion. Only the 5% threshold was rendered.
