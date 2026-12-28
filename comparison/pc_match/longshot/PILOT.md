# In-game pilot, 27 December 2026

The compositor's temporal path reduced motion-compensated luma change from
3.80 to 2.56 codes relative to its spatial path. The provider replays were
near one code. The Zero temporal output also had the strongest neighboring
pixel differences. Those can include retained detail, noise and aliasing.
Measure both change and gradient when tuning. Smoothing alone can make
the first measurement look better.

## One paired opening shot

An owner's local 3D game under [the isolated operator](README.md) drew
24 consecutive pictures at 768×432 and upscaled them to 1152×648 through
native Linux DLSS. The test changes the four camera offsets to match
Zero's jitter assist **after** the renderer accepts the projection. It
records actual picture displacement from the camera and verifies six
complete RGSS cycles. Each take is before the HUD. This is one camera
move in the opening sequence, with neither gameplay input during the shot
nor any independent high-resolution reference.

| Method | Change | 95th | ≥16 codes, ppm | Gradient | Distance to live |
|---|---:|---:|---:|---:|---:|
| Spatial Zero, shifted | 3.795 | 16 | 49,840 | 3.171 | 4.237 |
| Spatial Zero, recentered | 2.961 | 13 | 32,634 | 2.936 | 3.813 |
| Temporal Zero | 2.560 | 10 | 22,553 | 3.321 | 3.697 |
| Native Linux DLSS replay | 1.023 | 4 | 2,918 | 2.544 | 1.556 |
| FSR 4.1.1 INT8 replay | 1.074 | 4 | 3,341 | 2.506 | 2.773 |
| Live DLSS | 1.068 | 4 | 2,838 | 2.673 | 0 |

The table uses pairs ending at frames 8–23. Depth agreement and bounds
leave 11,219,198 common samples. Of those, 11,218,902 move at least
0.25 output pixel. Only 50 meet the still threshold, far too few to rate
stillness. Change is the mean absolute difference to the previous output
warped with renderer flow. Gradient is the mean absolute difference to
right and lower neighbors. Distance to live measures disagreement with the
actual game's pre-HUD output. All three use luma in 8-bit sRGB codes.

* The [receipt](../evidence/longshot/pilot.json) binds packet and stream
  identities, controller, provider, replay and metrics. The headless
  process used a fresh disposable user, read-only installed data, isolated
  network namespace, the normal strict sandbox, and no desktop or audio
  device. The preflight verified all 57 installation entries. The signed
  runtime, mapped executable and successful evaluations were observed.
  A graceful private quit completed.
* The integrated provider was native NVIDIA NGX Super Resolution 310.9.16
  on a GeForce RTX 3080 Laptop GPU. The default Quality preset reported
  by the application was K. It saw warm history, square-root LDR in
  RGBA16F and ordinary depth. The live input used the active corner of a
  larger image. No input or output channel was clipped during packing.
* The offline workers started empty, at a nominal 60 Hz. All four GPU
  replays were byte-identical on repetition. The vendor replays saw the
  same quantized active color, measured offsets, reversed finite depth
  and motion. The FSR 4.1.1 INT8 compatibility port reported all twelve
  original passes on each of three logged dispatches. The [provider
  protocol](../PROBE.md) distinguishes this path from stock AMD support.
* Only color and labels were visible to the Grid Any GPU compositor.
  The [control build](../CYCLES_RESULTS.md) starts with `bba27e6f`,
  uses zero requested sharpening and locked 17 of the 24 frames. The
  phase votes for frames 8–23 had mean winning support of 56.25%, with
  no rotation. A further replay using `score_zero.py` gave zero deltas
  against the original four paired blocks.
* The game provided nonzero motion throughout and 83–115 skinned draws
  per frame. Camera-derived motion and the 5% depth test can still miss
  disocclusion, lighting changes and transparent effects. This first
  run seeded the menu pipeline cache. While compiling additional shaders,
  the host logged 31 omitted compute dispatches before the first capture
  wait marker and none after it. Logs have a throttle. Treat this run as
  a tuning pilot and reserve later takes for validation.

This measures the behavior of reconstructions on a shared renderer input.
It does not rank perceived quality or establish timing, battery use, frame
pacing, on-device behavior, HUD quality or parity. Use the [independent
Cycles comparison](../CYCLES_RESULTS.md) for fidelity measurements and
[the balanced dispatch experiment](TIMING.md) for replay shader timings.

### Local recheck

With the private take, packed input and completed comparison still present,
create a new numeric receipt and compare it with the committed file.

```sh
env THOR_JOBS=1 python3 -B "$L/receipt.py" \
    "$WORK/take7" "$WORK/pilot" "$WORK/replay-pilot" "$WORK/check.json"
cmp "$WORK/check.json" "$L/../evidence/longshot/pilot.json"
```

The absolute game paths and all image streams stay local.
