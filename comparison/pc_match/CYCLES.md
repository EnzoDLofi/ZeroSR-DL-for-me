# Blender Cycles engine comparison

This third family uses an actual rendering engine with its own acceleration
structures, camera projection, motion and depth passes. The turbine scene is
original. It consists of 556 mesh objects, including a rotating 13-blade
impeller, moving instrument carriage, foreground grating, safety rails,
angled pipes and a bank of gauges. There are no external scene assets.
The aim is an independent check on two assumptions of the earlier procedural
worlds, their image formation and their motion fields.

The engine produces the same files that a game could supply at a pre-AA
capture point. It runs on the CPU ahead of the vendor session. These are
offline engine frames. They do not exercise a game's render graph, dynamic
resolution, HUD, anticheat, presentation or the vendor's game-specific
configuration. No game or launcher is used. This test cannot establish
game compatibility or input-to-photon latency.

The [recorded comparison](CYCLES_RESULTS.md) includes the startup window,
locked interval, three-cycle recurrence, spatial detail, first exposures and
repeats on a shared GPU.

## Capture once

Use a private location with about 2 GiB free for working files and extra
space for any retained streams. This path was checked on Linux with
Blender 5.3.1, its Python modules NumPy and OpenEXR, `taskset` and `zstd`.
The program launches a clean single-thread Cycles process with factory
startup, offline mode, automatic script execution disabled, a private
home and no desktop session. The executable must be on the command path.
No user startup file or scene is loaded. Temporary EXR files are decoded
and removed frame by frame. Each capture directory must be new.

The commands use the [standard replay setup](README.md#setup). Capture and
replay are separate. Only the second stage needs vendor libraries and an
appropriate GPU. The capture logs, build identities and maximum validation
errors are retained with the cache.

```sh
env THOR_JOBS=1 python3 -B "$V/test_cycles.py" --engine
env THOR_JOBS=1 python3 -B "$V/cycles_capture.py" pack \
    "$WORK/cycles-cache"
env THOR_JOBS=1 python3 -B "$V/build.py" \
    "$WORK/phase" --phase
env THOR_JOBS=1 python3 -B "$V/cycles_capture.py" run \
    "$WORK/bin" "$WORK/cycles-cache" "$WORK/turbine" --dlss "$DLSS" --fsr4 "$FSR" \
    --retain turbine-pan --pack-phase --phase-bin "$WORK/phase" --phase-matched
env THOR_JOBS=1 python3 -B "$V/summarize.py" \
    "$WORK/turbine-summary" "$WORK/turbine" --cycles
```

Use `--cases turbine-walk` on both stages to select one path during
development. The `--cycles` aggregate check requires all three paths.
A candidate Zero-only run takes `--previous "$WORK/turbine"` or
`--previous "$WORK/turbine-summary/provenance.json"` in place of
`--dlss` and `--fsr4`. Use a fresh output directory. Original camera and
shader controls, source streams and the entire engine manifest must match.
Use the standard [anonymous viewer](README.md#blind-motion-review) on a
retained capture. Keep its key outside the viewer directory.

## Repeat on frozen controllers

Keep `cycles-cache` and the matching `provenance.json`. The [phase
diagnostic](PHASE.md) accepts the recorded baseline plus a new control and
candidate pair. Specify `CONTROL` and `CANDIDATE` as local paths to frozen
`chain_replay` executables. Use the original quality scorer build settings.
Control images must match every original Zero temporal image exactly.
For comparisons with the recorded run, use the compact
[engine index](evidence/turbine/provenance.json) if the original summary is
unavailable. The original cache is still required.

```sh
run_controller() {
    env THOR_JOBS=1 python3 -B "$V/build.py" \
        "$WORK/paired-$1-bin" --zero "$2" &&
    env THOR_JOBS=1 python3 -B "$V/cycles_capture.py" run \
        "$WORK/paired-$1-bin" "$WORK/cycles-cache" "$WORK/paired-$1" \
        --previous "$WORK/turbine-summary/provenance.json" --phase-bin "$WORK/phase" --phase-matched
}
run_controller control "$CONTROL"
run_controller candidate "$CANDIDATE"
python3 -B "$V/controllers.py" "$WORK/turbine-summary/provenance.json" \
    "$WORK/paired-scores" "$WORK/paired-control" new="$WORK/paired-candidate"
```

The original [shared-domain repeat](METER.md) used the following extra step.
The NVML index must match the GPU used by all three programs.

```sh
env THOR_JOBS=1 python3 -B "$V/repeat.py" \
    "$WORK/bin" "$WORK/turbine/turbine-pan" "$WORK/turbine-repeats" \
    --cycles "$WORK/cycles-cache/turbine-pan" --dlss "$DLSS" --fsr4 "$FSR" \
    --repeats 3 --energy-index 0
```

## Frozen controls

| Case | Seed | Camera | Mesh animation |
|---|---:|---|---|
| turbine-pan | 18113 | Horizontal displacement with gentle vertical motion | Accelerating rotor and sliding carriage |
| turbine-walk | 18121 | Forward and lateral motion with bob | Faster accelerating rotor and sliding carriage |
| turbine-still | 18127 | Fixed | Frozen |

The three paths use 24 frames at 30 Hz from 768×432 to 1152×648. Score
frames 12–23 and keep startup windows separate. The target is a regular
4×4 supersample grid, rendered at 4608×2592 and averaged in linear light.
The native baseline uses a 2×2 grid. The engine renders a separate sample
at the display center for class, instance and flow. Both supersample runs
must produce byte-identical center witnesses.

For the rotated-grid, centered and Halton inputs the renderer uses one
sample per input pixel, a narrow fixed filter, deterministic normal-based
emission and no denoising, stochastic lighting, temporal prefilter, blur,
texture bias, HUD or extra sharpening. Exposure is fixed. Linear radiance
is retained as RGB half floats for the target. Inputs and targets pass
through the same half-float to sRGB display transfer. The all-zero mask
records the absence of extra reactive layers. The moving cases independently
ablate vendor motion, depth, both signals and the reactive input.

## Engine geometry checks

* The [camera](https://docs.blender.org/api/5.3/bpy.types.Camera.html) uses a
  horizontal 16:9 gate with a one-radian vertical field of view. Shifting
  the lens by `(-dx / width, dy / width)` gives top-down picture displacement
  `(dx, dy)`. The actual projection matrix must place the center ray within
  0.00035 pixel of each requested label.
* The raw [render passes](https://docs.blender.org/manual/en/latest/render/layers/passes.html)
  are read as float EXR channels, before the view transform. Use the first
  Vector pair `(X, -Y)` for unjittered previous minus current motion in
  top-down pixels. The extra animation keys before and after the timeline
  give valid previous and next poses. The first published flow is reset
  to zero. The Depth pass must equal view-axis depth to 0.0001 scene unit.
  Convert it to reversed infinite depth with `0.05 / viewDepth`.
* Each object's pass index packs its unique object ID and surface class.
  For every input and display-center ray, project the Position pass through
  the analytic camera, undo the rotor or carriage transform as appropriate
  and project to the preceding frame. The independent motion calculation
  must match the engine Vector pass within 0.01 pixel on both axes before
  quantization. Only the engine pass reaches the integrated upscalers.
* Very thin triangles and the finite reconstruction filter give a measurable
  spread in projected hit locations. Per frame and axis the median absolute
  deviation from the requested pixel center must be below 0.0015 pixel,
  the 99th percentile below 0.01 and the maximum at most 0.08.
  These checks cover every hit. None are silently discarded.
  A preflight walk initially hit 0.132 pixel at frame 23, (524, 159), on a
  near-tangent rotor side. Instancing the same blade in local coordinates
  dropped that ray to 0.0753 pixel. The geometry, camera, trajectory and
  acceptance limits stayed fixed. All three scenes were recaptured before
  provider scoring.
* The manifest records SHA-256 identities for the scene script, Blender
  executable, all inputs, native AA and reference files, plus per-pass
  versions and the largest errors. Replay verifies the expanded data and
  reconstructs the ledger independently. Only RGB and the phase ledger are
  passed to the Zero executable. As with the station, the integrated arms
  receive the engine side channels.

## Bounded full-HD walk

`scale_cycles.py` keeps the turbine walk, moving geometry, camera and
seed, rendering a shared 1920×1080 reference and three new input
resolutions. The camera geometry, motion and per-input labels are
unchanged in format. Blender still runs on one CPU with offline factory
settings. Use a new private local output. All captures use one common
filesystem for hard-linked frozen references.

```sh
env THOR_JOBS=1 python3 -B "$V/test_scale_cycles.py" --engine
env THOR_JOBS=1 python3 -B "$V/scale_cycles.py" "$WORK/fullhd"
```

The original per-film limit is 18,000,000 samples. At full HD a direct
4×4 render would need 33,177,600. [subpasses.py](subpasses.py) instead
renders four 3840×2160 films per frame. Each has 2×2 samples, shifted
by every combination of ±0.25 **film** pixel on the two axes. The
resulting display positions are {1/8, 3/8, 5/8, 7/8} squared. Each film
is reduced in linear FP32. The four reductions are averaged before
rounding to FP16 and encoding sRGB. Each shift is checked against
Blender's actual projection. Geometry and native 2×2 AA are independent
passes with unchanged center verification. One frozen truth and native
AA archive serves all input sizes. Every restore verifies its SHA-256.

This preserves sampling locations within camera and render-filter
tolerances. In a four-frame 384×216 fixture, direct and interleaved
16-sample references had mean absolute linear RGB difference
0.00000496 and maximum 0.047. Displayed mean absolute difference was
0.00119 codes including alpha with a maximum of 21. Inputs, masks,
display-center motion and IDs matched exactly. Do not substitute one
rendering method's hashes for the other's.
