# Which surfaces lose temporal stability?

[motion_bins.py](motion_bins.py) and [the scorer](motion_bins.cpp) read
finished RGB images. They never give an upscaler a new input. This is
a diagnostic of the [four-size station walk](SCALES.md) and the
[full-HD Cycles walk](CYCLES.md#bounded-full-hd-walk). The image targets
use independent rendering. Camera movement and compositions differ
between scenes. Compare methods within a walk before comparing walks.

## Reproduce from retained images

The reference directory for station is the earlier
`station-cache/station-walk` directory. Its truth hashes must equal
those of every input size. For Cycles pass the root of the three
full-HD archives. RGB files can be raw or losslessly compressed with
zstd. A missing or changed image aborts the comparison.

```sh
V=comparison/pc_match
env THOR_JOBS=1 python3 -B "$V/test_motion_bins.py" "$BIN"
env THOR_JOBS=1 python3 -B "$V/motion_bins.py" \
    "$STATION" "$REFERENCE" "$STATION/summary/provenance.json" "$WORK/station-hist"
env THOR_JOBS=1 python3 -B "$V/motion_bins.py" \
    "$TURBINE" "$FULLHD" "$TURBINE/summary/provenance.json" "$WORK/turbine-hist" --scene turbine
```

## Additional controllers

[walks.py](walks.py) runs all sizes. With `--previous` it checks the
prior receipt, replays a paired Zero binary using `run.py` and packs
the temporal output for analysis. The moving input, labels, output
reference, engine evidence and metric binaries must match. A rerun
of the original control can also require `--identical`. The new
candidate build contains only the Zero controller and scoring tools.
No vendor library or adapter is required in that build.

```sh
env THOR_JOBS=1 python3 -B "$V/build.py" \
    "$WORK/new-bin" --station --zero "$CHAIN"
env THOR_JOBS=1 python3 -B "$V/walks.py" \
    "$WORK/new-bin" "$PHASE" "$WORK/new-station" \
    --previous "$STATION" --proof "$STATION/summary/provenance.json"
env THOR_JOBS=1 python3 -B "$V/motion_bins.py" \
    "$STATION" "$REFERENCE" "$STATION/summary/provenance.json" "$WORK/paired-station" \
    --candidate trial="$WORK/new-station"
```

For Cycles add `--cycles "$FULLHD"` to the walk command. Use
`--scene turbine`, the corresponding capture, reference and receipt
arguments above and a new output for the histogram command.
The histogrammer checks all arms on identical display pixels. An
additional label must identify the same controller throughout.
Use up to four new labels at once.

## Bins and measurements

Each joint cell is indexed by display-center surface class, frame
modulo four, exact scene flow speed, neighboring geometry, history
association and wire adjacency. The scorer checks the full Cartesian
table for support drift, then independently reproduces the settled
quality, severe counts and tracked temporal error of every class and
the paired counts of every phase. Individual input-size CSVs preserve
the joint counts and sums. Receipts bind those larger private files.
The summary tables project the cells onto separate axes. **Do not
sum different projections.** Within each one the bins are disjoint.

`class_cycles.csv` separately retains the full three-cycle statistics
from [phase.py](phase.py). Those use the class at the final point of a
complete track. The matched pass fixes the clip's overall high-frequency
energy, with one gain for the whole arm. It does not fit a separate
gain inside each class. The adjacent-frame histograms always use raw
output.

* **Time.** Score frames 12–23. Frame 11 supplies the first history.
  Each RGSS phase occurs three times. The centered control uses the
  same frame grouping. Differences can reflect motion and scene changes
  over time as well as a phase effect.
* **Speed.** Use the magnitude of the supplied display-center
  current-to-previous flow in display pixels per 30 Hz frame. The
  inclusive lower boundaries are 0, 0.25, 1, 3, 8, 16 and 32. Speed
  measures image displacement, not only camera movement.
* **Current geometry.** `interior` means every existing neighbor in
  the 3×3 display footprint belongs to the same class and instance.
  A `seam` has a different object ID within the same class. Other bins
  count neighbors with a different class, regardless of ID. There is
  no wrapped or invented border sample. High neighbor counts can mean
  thin structures, tips or three-way boundaries. A class indicates the
  center hit. The supersampled RGB target can still be a mixture.
* **History.** As in [metrics.cpp](metrics.cpp), a tracked sample's
  nearest old center must have the same class and object ID. Within this
  mask, `same` requires every positive-weight bilinear neighbor to
  agree. `mixed` has at least one different hit. `changed` and
  `outside` do not enter temporal denominators. Both still enter spatial
  metrics. Association is a one-frame test, separate from the longer
  [phase tracks](PHASE.md).
* **Wire.** The class includes railings, fine cables and similar narrow
  meshes. The rotor in Cycles is class 4 (`actor`), distinct from these
  stationary fixtures. The camera moves both on screen. `wire-distance`
  distinguishes wire centers, other centers with a wire neighbor at
  Chebyshev distance one, and the rest. Additional wire-specific
  projections cross neighboring geometry with speed and history.
* **Counts.** `p0` through `p64` count maximum absolute RGB channel
  error. `d0` through `d64` count the absolute luma error change
  against bilinearly transported prior error. The number in each column
  name is the inclusive lower boundary. The next column starts the
  next bin. The last includes all higher values. The temporal bins
  sum to `tracked`. Spatial bins sum to `pixels`.
* **Paired changes.** Each arm uses temporal Zero as the reference for
  `worse` (strictly greater absolute error change), `added` (crosses
  up through 16 codes) and `removed` (crosses down through 16).
  These are counts. Check detail retention and spatial error with the
  temporal tail. Smoothing can reduce both flicker and useful detail.
* **Contributions.** In `gaps.csv`, a group's RGB or temporal excess
  share divides its difference of **squared error sums** by that same
  arm pair's full-frame difference. Fractions can be negative or
  exceed one. A tiny denominator makes the share unstable. A zero
  denominator stays blank. The severe and temporal16 excesses are
  absolute count differences.

## Signs and instances

[wire_sites.py](wire_sites.py) independently gathers class-3 centers and
the same sparse temporal footprint using NumPy. It checks the raw and
interior-only totals, RGB errors, temporal tails, bias and signed detail
against the compiled diagnostic above. Pass the same four-arm captures
and the directory from the corresponding histogram command. If the
previous analysis included new controllers, append the same candidate
arguments here.

```sh
env THOR_JOBS=1 python3 -B "$V/wire_sites.py" \
    "$STATION" "$REFERENCE" "$WORK/station-hist" "$WORK/station-sites"
env THOR_JOBS=1 python3 -B "$V/wire_sites.py" \
    "$TURBINE" "$FULLHD" "$WORK/turbine-hist" "$WORK/turbine-sites"
```

Every wire center is classified as interior or boundary. The boundary
group includes same-class seams. Target edge response is reference luma
minus the four-neighbor mean. A response at least +12 is bright, at
most −12 dark, otherwise neutral. This only classifies the **target**.
Bias is signed output minus reference luma. Detail is the test-target
edge dot product divided by target edge energy. Neither a bias near
zero nor detail above one guarantees reconstruction. Check severe
errors, phase response and flicker alongside them. The per-instance
and pooled files include separate `all` rows, which already contain
the three signed bins.

[wire_groups.py](wire_groups.py) verifies the complete instance table
against the wire receipt and aggregates fixed object-ID ranges. Every
region partition must reproduce the pooled populations, severe counts
and squared temporal errors. Run this on each result.

```sh
python3 -B "$V/wire_groups.py" "$WORK/station-sites" "$WORK/station-hist" "$WORK/station-regions.csv"
python3 -B "$V/wire_groups.py" "$WORK/turbine-sites" "$WORK/turbine-hist" "$WORK/turbine-regions.csv"
```

## Measured wire stability

Each cell measures adjacent-frame RMS error change in luma codes.
The last two columns give the wire contribution to the **whole**
Zero RGSS excess squared temporal error against each integration.
NGX runs natively. INT8 uses the AMD model on the community Vulkan
adapter, as described in the [source-size protocol](SCALES.md).
Both integrations have engine signals.

| Scene and source | Zero RGSS | Zero centered | NGX RGSS | INT8 RGSS | vs NGX | vs INT8 |
|---|---:|---:|---:|---:|---:|---:|
| Station 540p | 34.46 | 36.23 | 12.00 | 20.71 | 40.6% | 35.4% |
| Station 720p | 25.22 | 28.61 | 9.83 | 11.79 | 37.5% | 33.1% |
| Station 900p | 24.75 | 23.86 | 9.33 | 11.12 | 43.5% | 38.7% |
| Station 1080p | 22.13 | 24.02 | 9.37 | 10.87 | 41.6% | 36.5% |
| Cycles 540p | 13.90 | 13.49 | 5.94 | 6.59 | 45.3% | 46.2% |
| Cycles 720p | 11.72 | 11.28 | 6.09 | 5.91 | 45.8% | 45.5% |
| Cycles 900p | 9.64 | 9.91 | 5.87 | 5.70 | 40.3% | 39.7% |

**Station.** The wire class covers 5.0% of settled pixels, with
1,192,666 temporal pairs. The [striped foreground rail](station_scene.inc)
(ID 13) carries 87.7–92.7% of the wire excess against NGX. At 900p,
892,431 pairs are in 3×3 interiors. Just 127,873 bright interior
pairs contribute 38.3% of the wire excess. Their RMS is 44.3 for
Zero, 9.4 for NGX and 13.0 for INT8, despite similar mean biases of
−22.3, −21.0 and −19.0. The problem persists inside a single object
and with an unchanged previous footprint. Wire speeds of 8–32 pixels
per frame contribute 30.5% of the full 900p gap against NGX and
27.2% against INT8.

**Cycles.** Wire centers cover 27.3%, with 6,479,707 temporal pairs.
The nine left vertical strips in [the scene](turbine.py) (IDs 508–516)
carry 53.9–55.7% of the wire excess against NGX. Across all wire
objects, boundaries account for 61.7–65.2% vs 28.2–33.1% in station.
This includes 376,296 tracked seams between different wire IDs.
Centers in other classes touching wire contribute another 8.8–12.6%
of the whole gap against NGX. Here the 3–8 pixel speed band alone
carries 25.9% of the full 900p gap against NGX and 24.5% against INT8.

**Phase.** The highest Zero wire RMS occurs at phase 3 for station
900p and phase 1 for Cycles 900p. At 720p the peaks shift to 1 and 0.
The three-cycle test at matched contrast gives period-four error of
8.65, 7.12, 2.83 and 3.58 codes for station 900p, in table order.
Cycles gives 2.58, 2.69, 1.13 and 1.21. A single phase penalty has
little support. Test repeated texture inside rigid surfaces as well
as current and previous boundaries. Keep the centered, matched-detail
and severe-error controls when changing phase or history weighting.
These populations overlap and cannot establish the cause by themselves.

| Evidence | Adjacent pairs | Contributions | Long tracks | Target signs | Object groups |
|---|---|---|---|---|---|
| [Station](evidence/scales/bins/receipt.json) | [Counts](evidence/scales/bins/histograms.csv) | [Gaps](evidence/scales/bins/gaps.csv) | [Cycles](evidence/scales/bins/class_cycles.csv) | [Edges](evidence/scales/bins/edges.csv) | [Regions](evidence/scales/bins/regions.csv) |
| [Cycles](evidence/fullhd/bins/receipt.json) | [Counts](evidence/fullhd/bins/histograms.csv) | [Gaps](evidence/fullhd/bins/gaps.csv) | [Cycles](evidence/fullhd/bins/class_cycles.csv) | [Edges](evidence/fullhd/bins/edges.csv) | [Regions](evidence/fullhd/bins/regions.csv) |

The complete joint and instance tables remain in the
[private extension](RETAINED.md#full-hd-source-size-extension).

## A focused controller comparison

A paired run can use `--only 1600x900` on both `walks.py` and
`motion_bins.py`. This still verifies the full predecessor manifest.
For the two experimental controllers fw0 and fp6 all four 900p
readbacks reproduced the earlier output exactly, with 17 locked frames.
Frames 11–23 returned identical post-motion and box planes across the
two builds. The [private archive](evidence/scales/wire900.json) binds
the executables, paired reports, maps, run logs and measurements.
It lives under `scales27/trial900` with a separate `SHA256SUMS`.

On the station rail fp6 added 1,863 severe pixels and removed 989
relative to fw0. RMS errors on the interior bright stripe rose
by 0.47 luma codes and 0.008 chromatic codes. Of 688 additions where the raw history
count was zero, every one was a dark edge. Three removals occurred
there. True displacement ≥4 pixels but estimated 0.5–4 pixels accounts
for 812 of the 874 net additions. On the Cycles strips, fp6 changed
just 0.4% of display centers and added 234 temporal excursions through
16 codes. For pixels occupied by those objects in the last three
frames but no longer on them, net severe changes were +11 on station
and +2 on Cycles. Frame-two rail exits contributed 396 extra temporal
excursions. A spatial exit does not establish a ghost.

To reproduce, run the preceding single-size candidate commands for
two builds, including both candidate names in the histogram and site
checks. Use the controller names in reference, trial order. All
commands operate on private captures. Only state readback needs Vulkan.

```sh
arms=(fw0="$OLD" fp6="$NEW")
workers=(--worker fw0="$OLD_BIN" --worker fp6="$NEW_BIN")
one=(env THOR_JOBS=1 python3 -B)
gpu=(env THOR_JOBS=1 python3 -B)
"${one[@]}" "$V/wire_pair.py" "$REF" "$BINS" "$REGIONS" "$PAIR" 1600x900 "${arms[@]}"
"${gpu[@]}" "$V/wire_state.py" "$REF" "$BINS" "$STATE" 1600x900 "${arms[@]}" "${workers[@]}"
"${one[@]}" "$V/wire_motion.py" "$REF" "$BINS" "$PAIR" "$STATE" "$FLOW" "${arms[@]}"
```

`$REF` denotes the display truth root for the selected scene. Use the
histogram directory from `motion_bins.py` for `$BINS` and the CSV
from `wire_groups.py` for `$REGIONS`. The three outputs must be new.
[Pair](wire_pair.py) separates changes along equal RGB channels from
the orthogonal chromatic residual. Its `pull` projects signed error
onto the previous visible color difference where that difference is
at least 16 codes RMS. [State](wire_state.py) verifies unchanged
output and retains only voted flow and box records. [Motion](wire_motion.py)
independently checks the paired temporal and severe counts. Its speed
bins reflect an experiment's display filter. The box count precedes
screen pinning. These are associations, not branch traces.

### Is the motion present?

Each entry is the percentage of centers with a vector within
0.5 / 1 / 2 display pixels of true motion. Four candidates are the
2×2 bracket of the selected half-resolution cell. Sixteen expand that
bracket by one tile on each side. These are **oracle** choices.

| Foreground | Selected | Smooth 4 | Smooth 16 | Fine 4 | Fine 16 |
|---|---:|---:|---:|---:|---:|
| Rail | 7 / 18 / 32 | 12 / 29 / 47 | 19 / 43 / 63 | 14 / 34 / 54 | 26 / 52 / 74 |
| Rail bright interior | 5 / 13 / 27 | 8 / 21 / 37 | 14 / 33 / 51 | 9 / 24 / 43 | 19 / 40 / 59 |
| Rail dark interior | 8 / 21 / 36 | 12 / 30 / 47 | 19 / 43 / 63 | 15 / 36 / 55 | 26 / 53 / 73 |
| Strips | 2 / 4 / 10 | 3 / 7 / 15 | 6 / 13 / 25 | 4 / 9 / 17 | 10 / 20 / 32 |
| Strip bright interior | 1 / 4 / 10 | 3 / 6 / 14 | 6 / 12 / 24 | 4 / 8 / 16 | 10 / 20 / 32 |
| Strip dark interior | 2 / 4 / 9 | 3 / 6 / 15 | 5 / 12 / 24 | 4 / 8 / 16 | 9 / 19 / 31 |

Use the same shell variables as above. The [tile check](wire_tiles.py)
reruns one worker and checks the registered output, state and zero
phase correction. The [support tool](wire_support.py) also evaluates
coarse and picked vectors after scaling from pyramid texels. The
fine and smoothed planes already contain display-pixel vectors.

```sh
"${gpu[@]}" "$V/wire_tiles.py" "$REF" "$BINS" "$STATE" "$NEW_BIN" "$TILES" fp6="$NEW"
for job in support modes samples; do
    opts=()
    if [[ "$job" = samples ]]; then opts=(--worker "$NEW_BIN"); fi
    "${gpu[@]}" "$V/wire_$job.py" "$REF" "$BINS" "$STATE" "$TILES" \
        "$WORK/$job" "${arms[@]}" "${opts[@]}" || exit 1
done
```

The [mode check](wire_modes.py) uses only tile vectors for prediction.
Its local confidence weight follows the fine-stage information and
residual terms in the smoothing shader. Each peak averages the most
strongly supported 1.25-pixel neighborhood, then removes those votes.
The first peak is within one pixel on 22.9% of rail centers. The best of
two reaches 32.3%, three 37.3%. The best of three whole-frame peaks
reaches just 1.2%. On vertical strips, the best of three local peaks
reaches 9.1%. Voting on horizontal motion alone reaches 72.8% against
horizontal truth. A long vertical edge constrains x better than y.

The [tap check](wire_samples.py) tests the nearest actual RGSS sample
to the current center and to its true prior projection. It requires
a half-pixel footprint at the donor camera's display scale and first-hit
depth consistent with the surface. It checks the strip's world x as
well. It omits a full analytic self-occlusion test. On rail and strips,
67.4% and 68.7% have a current tap and another 21.0% and 20.9% have
only a prior one. All accepted current taps have measured motion within
half a pixel of the display center. On the prior-only population, actual
post-motion locates the exact prior tap 9.1% and 2.1% of the time.
The best of sixteen fine vectors reaches 32.5% and 11.3%. These support
limits describe this point estimator on two development clips.
