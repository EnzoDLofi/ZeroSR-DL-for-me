# Continuous resize and input controls

This extension of [the size sweep](SCALES.md) keeps one GPU context
alive across resolution changes at a fixed 1920×1080 output. Each size
uses a fresh render of the same walk at each frame time. All scores use
the same per-pixel target and 30 Hz source clock. GPU timestamps in the
local logs come from serial, contested runs and serve diagnostics only.

## Station walk on the RTX 3080 Laptop

The [58 comparison arms](evidence/transitions/quality.csv) share a
single camera path. The [input and output hashes](evidence/transitions/provenance.json)
bind these observations to the archived ZeroSR baseline. The
[12 shorter validation runs](evidence/transitions/validation.json)
cover 168 frames with no reported errors, including the 540p Quality
allocation. They used Khronos 1.4.370 and NVIDIA 620.85.02 with
the workers built at `32a4d8d5`. Each session started cold.

Each cell gives whole-run display PSNR in dB followed by registered
residual flicker in code values. Higher PSNR and lower flicker are
preferable. The centered column uses the unjittered render. RGSS
comparisons use the same shifted renders across all three providers.
The integrated providers also have engine depth, exact motion, a
reactive mask and the camera parameters their interfaces accept.

| Walk | Zero centered | Zero RGSS | DLSS RGSS | FSR4-VK INT8 RGSS |
|---|---:|---:|---:|---:|
| 1600×900 | 29.53 / 9.54 | 28.51 / 11.00 | 30.57 / 5.35 | 31.44 / 4.96 |
| 1201×675 | 27.67 / 11.74 | 26.77 / 13.07 | 29.17 / 5.92 | 29.81 / 5.87 |
| 960×540 | 26.14 / 13.48 | 25.54 / 14.39 | 27.63 / 6.84 | 27.96 / 7.88 |
| 900p with exposure change | 30.60 / 8.40 | 29.35 / 10.05 | 30.83 / 5.34 | 32.07 / 4.80 |
| Holds of 12 frames | 28.86 / 10.03 | 27.07 / 12.93 | 30.56 / 5.20 | 31.12 / 5.06 |
| New size each frame | 28.69 / 10.76 | 26.40 / 14.68 | 30.51 / 5.31 | 30.81 / 5.39 |

The main regression on this walk is visible before lock. Zero reports
17 locked frames of 24 on each fixed input. The last 12 frames at
960×540 reach 26.54 / 12.50 with RGSS and 26.48 / 12.99 centered. The
settled PSNR deficit against the vendors remains about 2 to 2.5 dB.
In a 12-frame hold after a size change, the first eight frames are
unlocked. Across the 48 frames the slower schedule reaches 17 locks
and the fast schedule reaches zero. On the fast schedule the two
integrated controls with resets at every change also lose ground,
to 27.94 / 11.74 and 28.22 / 10.81 respectively. Keeping their
histories is the main comparison. The reset runs help isolate the
effect of asking for a fresh start at every switch.

On the SDR brightness step, external unit and auto exposure produced
identical RGBA output bytes on each vendor. The station field-angle
correction also kept the same FSR4-VK bytes on the fixed walk. Changing
only the Halton wrap to the live FFX query moved the 900p FSR4-VK result
from 31.38 to 31.45 dB and the odd result from 29.97 to 29.99 dB.
These controls cannot establish effects in other scenes, engines or
color spaces. Use the native-contrast and matched-contrast columns
together. Multiple windows over this one walk are correlated.

## Conditions

* **Optics.** The finite vertical field of view for station is twice
  atan(540 / 1230), about 0.82738 radians. Compare the FSR4-VK replay
  with that angle against the older one-radian setting on the fixed
  walk. The other station inputs keep the same reverse depth, motion
  in render pixels, jitter convention, mask, zero mip bias and HUD.
* **Sequence.** Widescreen 1600×900 and odd 1201×675 runs have centered,
  shared RGSS4 and two separate Halton sequences. Earlier tests rounded
  the cycle up to 12 and 21. The current FFX provider answers 11 and 20
  for these sizes. Every offset in the provider sequence is checked
  against a live API query. Both vendors receive the same pixels in
  either Halton comparison. Zero uses its actual four-phase ledger
  and its centered path. No Halton result is attributed to Zero.
* **Exposure.** Apply −2 EV to the scene in linear light on frames
  8 through 15, before painting the HUD. Require the same geometry,
  motion, masks and all other color frames as the unchanged walk.
  Run both vendors with explicit unit exposure and again with their
  auto-exposure option and no external texture. This is an SDR brightness
  change. HDR tone mapping and a changing pre-exposure buffer remain
  outside the study.
* **Size.** Hold 1600×900, 1201×675, 960×540 and 1600×900 for 12 frames
  each. Also switch every frame through the first, second, first and
  third sizes, giving the same number of frames at each resolution.
  Each vendor gets a continuous run and a second RGSS run with an
  explicit history reset whenever the active size changes. Zero uses
  its ordinary size-change policy. The indexed compositor receives
  only color, geometry indices and the jitter ledger on a simulated
  clock. It cannot see the per-pixel engine data or the other outputs.
* **Provider mode.** Dynamic runs keep NGX Quality and test the active
  extent against the library's valid range. The 960×540 fixed control
  also uses Quality with the recommended 1280×720 feature allocation,
  a 960×540 render subrect and 960×540 inputs. The historical twofold
  [Performance control](VALIDATION.md) uses a different setup. FSR4-VK
  4.1.1 uses the INT8 model and its dynamic flag for changing sizes.
  The provider log samples its first three dispatches. The host trace
  checks every dispatch.

## Run from the workspace root

Use the same SDK, Vulkan, EGL and patched compositor paths as the
[ordinary build](README.md). Choose local private paths for the two
scratch areas. The larger test uses about 3 GiB in TMPDIR and 1.2 GiB
under WORK for temporary source rolls. Each case keeps only checksums,
traces, reports and per-frame scores. Start with a fresh run directory.

```sh
V=comparison/pc_match
mkdir -m 700 "$WORK/run"
env THOR_JOBS=1 python3 -B "$V/build.py" "$BIN" \
    --ngx "$NGX" --ffx "$FFX" --chain "$CPP" --station --transitions
env THOR_JOBS=1 python3 -B "$V/transition_validate.py" \
    "$BIN" "$WORK/validation" --dlss "$DLSS" --fsr4 "$FSR"
for s in fixed odd half exposure drs
do
    env THOR_JOBS=1 python3 -B "$V/transitions.py" \
        "$BIN" "$s" "$WORK/run/$s" --source-temp "$WORK" --dlss "$DLSS" --fsr4 "$FSR" || break
done
python3 -B "$V/transition_summary.py" "$WORK/run" "$WORK/summary"
```

The short synchronization test requires the Khronos validation layer.
It enables that layer in its own process and requires proof of activation
on each worker. Keep the uninstrumented runs separate. Each fresh full
study scores native 4-sample AA and the comparison arms against a
256-sample display render. The 4-sample smoke option is excluded from
the summary. Whole-run scores include startup. Windows count frames
from zero. Age windows pool equal ages after the three slow switches.
Motion-compensated errors span the transitions, including the jump.

For a later Zero candidate use the same commands with its matching
fixed and indexed binaries and a fresh output root. Replace the two
provider flags of each study with `--previous "$WORK/run/$s/report.json"`.
The renderer, metric, camera references and source hashes must match.
For an external candidate, use `--chain "$CPP" --sr-source "$ZERO_ROOT"`
on the build command. This runs the trusted tree's own
`temporal_bench/build_chain.sh` twice and rejects changed compositor
headers, worker sources or DroidDeck inputs across those builds.
Compare the resulting fixed binary hash against the nominated executable.
Run `transition_summary.py "$WORK/run" "$WORK/paired" --candidate "$WORK/contender"`
to recheck the matched study and add its contender rows to the same
window table. A changed target, method or mixed candidate build fails.
These are public development cases. The [private two-take procedure](longshot/HOLDOUT.md)
stays independent.
