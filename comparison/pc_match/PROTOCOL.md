# Quality protocol

Fix the test family, camera, seed, resolution, timing, reset indices, hue and
exposure before examining scores. Use **clips**, never phases or pixels, as
the independent unit. Keep the integration chart separate. Changes selected
using a run turn that run into development data. Reserve a fresh scene family
and game recordings with a new camera path before fitting again.

## Scene groups

* A procedural station facade has a tile field, lit windows, small signs,
  slanted cables and a foreground vehicle. Hold the image still, pan slowly,
  stop, turn quickly or cut. Separate moving silhouette, thin railing,
  wind-bent foliage, translucent reflections, sparks, stochastic noise, soft
  coverage and an upstream temporal filter. Fixed, fully shifted, hidden and
  post-composited UI have separate identities. They share the same timeline.
* Use the companion 3D world as a second family. Include a held-out seed,
  camera rotation and translation, material animation and the moving actor.
  Run the same world with and without HUD. The known scene family counts as
  development evidence, even at a fresh seed.
* Include 960×540, 1280×720, odd sizes and near-native input to 1920×1080,
  plus a size change while the scene moves. For a boundary reset report both
  cold and settled frames. Resetting separate processes does not test live
  resize stability. Keep that device-specific test separate.

## Comparisons

Render a common linear supersampled target at each display instant, expose
its sRGB display image, and include a native four-sample AA baseline. Never
bias the target. Cross input texture selection independently with camera
jitter. At each input bias compare

1. Centered Zero spatial reconstruction.
2. Zero spatial on shifted input recentered from that picture alone.
3. Zero temporal on the same shifted frames. Retain the lock and fallback
   history. Keep sharpening off for the primary comparison.
4. DLSS and the INT8 Vulkan compatibility implementation with integrated
   motion, depth and jitter. The shared rotated grid is the paired test.
   Give both integrated products the longer Halton sequence as a separate
   control. Also run centered and remove motion, depth or both in turn to
   measure how much the side channels contribute.
5. Reuse camera, target and split at fixed bias when varying only jitter.
   Reuse sequence and target at each additional bias. Keep separate reports
   for the zero-bias and negative-bias cells.

Do not silently drop a hard clip when an adapter fails, when the compositor
loses its phase lock or when an API rejects a size. Retain the outcome and
count only successful paired observations in comparisons. A missing provider
remains missing.

## Endpoints

Compare displayed RGB error, linear-light error and PSNR, severe pixels
(maximum absolute channel error ≥64 on a 0–255 scale), worst local regions,
signed bright/dark edge errors, high-frequency contrast and detail that
disappears. Score temporal error after warping the previous residual using
unjittered output-space engine motion. Reject discontinuities and identity
mismatches. Track newly exposed background regions after a moving occluder
and report several ages, including how many pixels remain. Inspect both raw
output and a separately identified contrast control. Never select the best
metric per arm.

Focus settled results on frames from index 12, while retaining all cold
frames and transitions. Include scene cuts in the scored stream. Report
timing separately from quality. Use paired differences and a clip-level
bootstrap only where multiple comparable clips exist. Close margins, rare
persistent artifacts, domains absent from the holdout and any bias from
the compatibility provider remain material limits on a parity claim.

A blind normal-speed viewing package needs shuffled left/right order and
neutral labels. Keep its key separate. Creating a package or inspecting
still crops does not constitute observer preference data.
