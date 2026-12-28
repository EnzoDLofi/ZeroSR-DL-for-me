# Independent station comparison

Use `station.py` for the second scene family in the [quality protocol](PROTOCOL.md).
See the [first frozen results and repeatability audit](STATION_RESULTS.md).
The renderer is self-contained. It needs C++17, EGL and offscreen OpenGL 4.5.
No game, window, asset pack or training data is required. The library and driver
requirements of the [matched replay](README.md) still apply. Keep the raw output
and provider logs in private scratch. Commands here assume its shell variables.

```sh
env THOR_JOBS=2 python3 -B "$V/build.py" "$WORK/station-bin" \
    --station --chain "$CPP" --ngx "$NGX" --ffx "$FFX"
env THOR_JOBS=1 python3 -B "$V/test_station.py" "$WORK/station-bin"
env THOR_JOBS=2 python3 -B "$V/station.py" \
    "$WORK/station-bin" "$WORK/station-primary" --dlss "$DLSS" --fsr4 "$FSR" --retain station-pan
env THOR_JOBS=2 python3 -B "$V/station.py" \
    "$WORK/station-bin" "$WORK/station-controls" --dlss "$DLSS" --fsr4 "$FSR" --controls
```

## Frozen wave 0

Each timeline runs for 24 frames at 30 Hz from 1280×720 to 1920×1080.
Use frames 12 through 23 inclusive for settled scores while retaining every
frame, including startup and the reset at the halfway cut. Measure temporal,
current-only and centered Zero, native 4-sample AA and both integrated products
(DLSS SR and FSR 4.1.1 INT8 Vulkan compatibility). Primary vendor runs include
the shared rotated grid, the centered control and longer Halton sequence.
The pan and turn also drop each side channel separately and both together.
Keep the three jitter choices at identical input LOD bias 0.

| Path | Seed | Camera | Geometry and effects | HUD |
|---|---:|---|---|---|
| station-still | 7001 | Locked | Tram and foliage frozen | Hidden |
| station-pan | 7229 | Slow pan | Moving tram and wind | Fixed |
| station-walk | 7351 | Advance and bob | Moving tram and wind | Blinks |
| station-turn | 7411 | Fast yaw | Tram, wind, glass and sparks | Shifted |
| station-brake | 7481 | Stop and reverse | Static, no tram | Hidden |
| station-cut | 7523 | Hard cut | Tram, wind, glass and sparks | Post |

For paired controls, change one setting at a time from `station-pan`. Keep
the rotated grid and centered input. Separate hidden, shifted, blinking and
post-composited HUD. Compare neither moving element (`bare`), only the tram
(`tram`), only wind (`wind`), and both (the primary run). Add glass or sparks
separately. For input-only changes, try sensor noise (`grain`), 2×2 area
samples (`soft`), a depth-rejecting temporal prefilter (`taa`), or change
material LOD bias to log₂(input/display) or that value minus one. The latter
names, `pan-native` and `pan-amd`, refer to bias policies only. These controls
reuse the same path and are excluded from the six-path average.

## Geometry and signal contract

The separate [visibility diagnostic](ORACLE.md) checks whether individual
past samples actually survive reprojection onto this geometry.

The compute shader traces perspective rays into an original tiled station,
skyline, transit car, backlit signage, hanging wires, railing and foliage.
Local geometry and texture are procedural. The camera, material and geometry
are independent of the earlier scenes. Supersample each display pixel with
16×16 rays and integrate in linear light at zero display LOD bias. Native AA
uses the same camera and a 2×2 grid. Use the center ray for surface identity,
motion and class, even on partially covered pixels. Truth retains FP16 RGB
and display sRGB witnesses. HUD coverage uses a separate 4×4 grid.

Labels express picture displacement in top-down input pixels. To render the
shifted picture, subtract the label from the ray's sample position. Motion is
previous minus current unjittered position, in input pixels for the integrated
methods and output pixels for the scorer. Reproject the camera and the moving
geometry, including the tram and the wind displacement, and reset on cuts.
Depth is reversed infinite, 0.05 divided by view z. Glass and sparks keep
underlying motion and depth, with a reactive mask for the composite. A single
motion vector cannot explain both layers. In-frame HUD gets zero motion and
near depth. Point-sampled fixed and shifted HUD use different input positions
but identical target positions. Post-HUD starts with exactly the hidden
inputs, then blends the native-resolution overlay in linear light on every
output before scoring. Its uncomposited output hash remains in the report.
The only side information for Zero is its phase label. The scene ID, flow,
reactive and depth files never go to Zero.

`test_station.py` independently checks projected motion, the sign of the
label at exact sample centers, the HUD compositor, transparent layers,
resets and truth invariance. Wave 0 was specified before scoring those
timelines. Development used different seeds. The six paths remain one scene
family. To test a further frozen change, `--wave N` adds 10007 × N to the
seeds. It produces fresh material and starting poses in this same family.
A wave used for tuning is development data thereafter.

## Pair another build

Build the candidate in a fresh directory with `--station --chain "$CPP"`.
No vendor SDK is required on a paired Zero-only run. Keep all rendering
sources unchanged. Select the same wave as the baseline and repeat with
`--controls` against its control directory when needed.

```sh
env THOR_JOBS=2 python3 -B "$V/station.py" \
    "$WORK/candidate-bin" "$WORK/station-candidate" \
    --previous "$WORK/station-primary" --retain station-pan
```

For a build that supports the optional first-frame recenter experiment,
add `--recenter` to the candidate only. Each paired invocation checks settings,
inputs including the ledger and engine buffers, and all six truth files by
SHA-256 before reusing the baseline. Any mismatch stops the run. The output
report records its exact predecessor and the command list stays with the run.
No candidate is selected using this suite. If the full capture directory
is unavailable, substitute
`--previous "$V/evidence/station/provenance.json"` to use the compact wave 0
index. This still requires all regenerated hashes to match.

For an anonymous motion review of the three baseline arms or the two Zero
builds, use the [local viewer](README.md#blind-motion-review). Keep the
generated key beside each package, away from the viewer.

```sh
env THOR_JOBS=1 python3 -B "$V/review.py" \
    "$WORK/station-primary/station-pan" "$WORK/station-blind"
env THOR_JOBS=1 python3 -B "$V/review.py" \
    "$WORK/station-primary/station-pan" "$WORK/station-duel" \
    --candidate "$WORK/station-candidate/station-pan"
```

## Audit the capture set

After the two baseline suites finish, generate the tables outside Git. The
`--station` audit also accepts just the six primary paths. It rejects a
partially supplied control suite, missing arms or patterns, altered settings,
mixed builds and provider substitutions. The controls verify which pairs must
share exact inputs, which share all truth files and where an effect must alter
the input or reactive mask.

```sh
env THOR_JOBS=1 python3 -B "$V/summarize.py" \
    "$WORK/station-results" "$WORK/station-primary" "$WORK/station-controls" --station
```

Use the matching `--wave` for other waves. The paired table subtracts each
comparator from Zero accumulation on each path and reports a whole-path
bootstrap. The additional `windows.csv` reports frames 0–6, 7–11, 12,
13–15 and 16–23 separately. These intervals expose startup and the first
pictures after the cut while counting actual lock events. Report per-window
PSNR from pooled RGB squared error and flicker from tracked samples only.
A missing flicker value means that no track survived in that window. Timing
stays in its own table. The standard summarizer without `--station` remains
available for subsets and Zero-only reruns.

## Checking a full repeat

Use a retained in-frame or hidden-HUD capture. The repeat program verifies
renderer, binary, input and retained image identities. Each fresh process
returns its own provider trace. The summary includes RGB differences and
separate alpha counts. To inspect a full redraw with a changed target, use
the second command with two complete reports. It refuses a changed camera,
input, provider or build. It lists all changed output digests even when the
mean scores are close.

```sh
env THOR_JOBS=1 python3 -B "$V/repeat.py" \
    "$WORK/station-bin" "$WORK/station-primary/station-pan" "$WORK/pan-repeats" \
    --dlss "$DLSS" --fsr4 "$FSR" --repeats 3
python3 -B "$V/redraw.py" "$WORK/station-primary/station-pan/report.json" \
    "$WORK/redraw/station-pan/report.json"
```

An optional [energy reader](METER.md) brackets the same retained repeats
with host timing and shared NVML and CPU-package counters.

## Fast controller experiments

Use `station_cache.py` when the same six RGSS inputs will be replayed repeatedly.
The input packing step requires `zstd` and runs the renderer once. Check every
input and truth SHA-256 against the selected control before compressing.
The default set uses about 1.9 GiB on this host. For subsets select `--cases`
on both commands. Use `--resume` on packing to extend a verified set.

```sh
env THOR_JOBS=1 python3 -B "$V/station_cache.py" pack \
    "$WORK/station-primary" "$WORK/station-bin" "$WORK/station-cache"
env THOR_JOBS=1 python3 -B "$V/station_cache.py" run \
    "$WORK/station-cache" "$WORK/station-bin/zero" "$WORK/station-bin" "$WORK/sanity" \
    --expect-identical
env THOR_JOBS=1 python3 -B "$V/station_cache.py" run \
    "$WORK/station-cache" "$WORK/candidate" "$WORK/station-bin" "$WORK/change" \
    --retain station-pan
```

To measure repeatable four-phase error across the same scene tracks, add
the optional [cycle diagnostic](PHASE.md) to the cached run.

The candidate is a standalone `chain_replay` executable or a `build.py`
directory containing `zero`. Use the directory form when requesting the
optional `--recenter` flag, which needs the build capability record. The
runner only executes the shifted temporal arm. It uses no vendor library and
performs no scene rendering. Each run verifies each expanded stream. The
Linux runner expands scorer references into anonymous files readable through
`/proc`. Allow about 1 GiB of memory for each active reference and additional
space for the compositor and scorer. Only source RGB and the phase ledger
reach Zero. The original post-HUD compositor runs on the output where needed.

`changes.csv` contains candidate minus control differences for both time
windows and an image equality flag. Each case also retains `report.json` and
the normal detailed scoring stream. Use the raw input capture for the
baseline side of a blind review. Supply the retained candidate folder as
`--candidate`. Repeated runs on a fixed camera set are development evidence.
