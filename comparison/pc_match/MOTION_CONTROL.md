# How much detail depends on the resolved motion?

Replacing one motion plane in a diagnostic replay improves all four moving
shots. Zero misses movement in regions where it trusts a stationary estimate.
On the turbine pan, correcting only estimates longer than half an output
pixel gives 0.49 dB. Allowing corrections to shorter estimates raises this
to 1.12 dB. The wire class gains 1.89 dB. On the station walk, correcting
already moving regions accounts for more of the total gain (0.69 of 0.84 dB).
Check both kinds of scene when changing the motion estimator.

These are sensitivity tests with extra information. Only the ordinary column
is available from the current post path. Neither game integration, training
nor a change to a shipping interface is required to reproduce the diagnosis.

## Measured changes

RGB PSNR in dB, pooled over frames 12–23 of each 24-frame 30 Hz RGSS source.
Each experiment begins from the same first ten inputs. All arms use 1.5×
output, sharpening off and identical registration, phase and history logic.

| Camera | Ordinary | Small errors corrected | Large errors corrected | Already moving corrected | All eligible corrected |
| --- | ---: | ---: | ---: | ---: | ---: |
| Turbine pan | 26.849 | 27.142 | 27.590 | 27.337 | 27.964 |
| Turbine walk | 27.145 | 27.422 | 27.627 | 27.832 | 27.961 |
| Station pan | 28.604 | 28.936 | 29.054 | 29.211 | 29.508 |
| Station walk | 28.648 | 28.946 | 29.110 | 29.336 | 29.491 |

The [recomputed measurements](evidence/motion-intervention.json) include
engine input hashes, per-class scores and each worst tile's frame and location.
Flicker measures the RMS change in tracked luma error. Severe pixels have at
least one channel off by 64 codes or more. The worst column gives maximum
32×32 RGB mean absolute error at any measured time. Each pair compares
ordinary and all eligible.

| Camera | Eligible cells | Flicker | Severe per million | Worst tile | Wire gain |
| --- | ---: | ---: | ---: | ---: | ---: |
| Turbine pan | 94.86% | 10.29 → 8.51 | 10,198 → 8,544 | 18.63 → 16.34 | +1.89 dB |
| Turbine walk | 92.71% | 10.72 → 9.08 | 10,425 → 8,766 | 16.07 → 14.04 | +1.15 dB |
| Station pan | 94.44% | 9.96 → 8.27 | 7,293 → 5,622 | 14.83 → 13.05 | +0.94 dB |
| Station walk | 93.77% | 9.42 → 7.91 | 9,359 → 7,361 | 17.46 → 16.70 | +1.03 dB |

## What was changed

* The temporary worker replaces the RG16F flow plane immediately after the
  half-resolution pass on frames 10–23. Each cell takes the vector at the
  centre of its 3×3 output footprint. No change is made to engine rendering,
  the earlier registration, or the associated confidence and history planes.
  Their downstream uses still respond to the changed motion.
* The proposal must be finite, under 100 output pixels per component, land
  inside the prior image after rounding the displacement to nearest even,
  and agree with its prior instance and class there. Other cells use their
  ordinary estimate. This is a correspondence proxy. Occlusion within an
  instance, mixed pixels and a change of surface inside a cell can still
  mislead it. The usual scorer independently uses its bilinear footprint test.
* Small and large partition eligible cells at maximum component error
  ≤1.2 vs >1.2 output pixels relative to the ordinary estimate. Already
  moving selects ordinary Euclidean length >0.5. This overlaps both groups.
  Effects need not add because the filter reuses prior output.
* Two negative controls, the instrumented worker with no replacement and
  the ordinary planes copied back, reproduce every output byte, state byte,
  frame score and summary. The run checks readback of the full vector stream,
  all 24 source identities, lock and activation transitions, 14 substitutions,
  and actual insertion of the Vulkan validation layer with synchronization
  checks requested. The ordinary and instrumented workers are built separately.

## Reproduce

Use the source and generated headers corresponding to Thor `895c6a4b`, the
same DroidDeck C++ tree identified in the receipt, and the two development
archives from [qualification](QUALIFY.md). Provide a working Vulkan loader,
Lavapipe, the Khronos validation layer and its shared libraries. Set
`VK_DRIVER_FILES`, `VK_LAYER_PATH` and the library search path as needed.
Run from this directory with the host worker allowance.

```sh
python3 -m unittest test_flow_control
python3 flow_control.py "$ARCHIVE" "$CPP" "$FRESH" --source "$SR"
python3 flow_report.py "$FRESH" "$RECEIPT_FROM_RUN" "$FRESH/measured.json"
```

The exporter checks the pinned report, binary hashes, paired provenance,
source, measurement streams and validation logs, then rebuilds pooled and
per-class numbers. Only the four named development shots are admitted.
This study cannot establish a production gain or an upper bound. The
estimator still has to recover the gain using only image history and jitter,
preserve static overlays and pass independent timing and camera checks.
