# Retained comparison files · 2026-12-27 UTC

The [compact index](evidence/retained.json) anchors a private file manifest.
It covers 2,277 files in 103 selections, totaling 5,152,845,541 bytes.
The original input captures and binaries are excluded from this repository. Its `RETAINED.sha256` has digest
`500cfed4e4f94e743c337a7c0c5b667fadc835f9db0fd0b7917320285db1e208`.
A digest verifies a surviving copy. It cannot recover missing data.

Set `STORE` to that private root, `V` as in the [build guide](README.md#setup)
and `WORK` to a **different**, writable scratch directory. Avoid writing
inside the frozen selections. The following is a read-only check. It does
not start any of the retained programs. It also checks the original source
textures, case and controller reports, cached indices and executable hashes
against the committed evidence.

```sh
env THOR_JOBS=1 python3 -B "$V/test_retained.py" "$STORE"
```

For the file audit alone use `retained.py verify "$STORE"
"$STORE/RETAINED.sha256" "$V/evidence/retained.json"` under the same wrapper.
The verifier checks the private manifest digest first. It recreates each
section in lexical path order, refusing symlinks, missing files and
unexpected files inside selected directories. The compact index records
per-section digests, total bytes and file counts. The private checksum
file is also compatible with `sha256sum -c` from `STORE`. Do not publish
its contents, the review keys, original logs, runtime files or archives.

## Recovery map

| Comparison | Inputs and programs under the private root | Outputs |
|---|---|---|
| First 3D worlds | `world-textures/tex0` through `tex5`, `b2` | `suite`, `controls`, `blind/index.html` |
| Resolution change | `world-textures/tau`, `b2` | `step`, `step-rerun` |
| Station | `station-v1`, `station-cache` | `station-primary` except pan, `station-redraw/station-pan`, `station-controls`, `station-summary`, `station-verified-blind/index.html` |
| Station coverage | `oracle-exact`, `station-cache` | `oracle-witness` |
| Station controllers | `cycle-bin`, `cycles-bin-{control-chain,r6,refit}/zero` | `all-{control-chain,r6,refit}`, `station-controller-windows`, `cycles-pan-refit`, `station-refit-blind/index.html` |
| Cycles engine | `cycles-v2`, `station-v1`, `cycle-bin` | `turbine-base`, `turbine-summary`, `turbine-repeats` |
| Cycles controllers | Same frozen controller binaries, plus `preview-replay` for `--recenter` | `turbine-{control-chain,r6,refit,preview}`, `turbine-controller-windows` |
| Engine blind review | `turbine-base` | `turbine-blind/index.html` for pan, `turbine-walk-blind/index.html`, `turbine-still-blind/index.html` |
| Private attachment | Selected `attach/` outputs and logs | Private attachment checks, kept outside this repository |

The superseded station pan is retained separately to audit the
[redraw](STATION_RESULTS.md). Use the redrawn report and cache as the
baseline. The selection skips convenience symlinks. If reconstructing a
station summary elsewhere, create a new directory in scratch with the
retained `station-primary-verified/commands.json`, link the five other cases
from `station-primary` and the pan from `station-redraw`. The scripts consume
case names from this file. Do not execute the recorded local command lines
on a different checkout.

The host's installed NGX runtime, original AMD SDK DLL, vendor source trees,
Blender installation, Android toolchains, private signed APKs and system
libraries stay outside this archive. The build and provider hashes identify
the versions used. The independent compatibility provider's local Vulkan
library and verification record are covered by the private manifest.
Availability and usage remain subject to the local SDKs.

## Test a later change

For a replacement Zero `chain_replay` binary at `TRIAL`, the following
example needs neither SDK nor vendor renderer. It uses the same inputs as
the registered controllers and preserves all prior results.

```sh
env THOR_JOBS=1 python3 -B "$V/station_cache.py" run \
    "$STORE/station-cache" "$TRIAL" "$STORE/station-v1" "$WORK/station-trial" \
    --phase-bin "$STORE/cycle-bin" --phase-matched
python3 -B "$V/controllers.py" "$V/evidence/station/provenance.json" \
    "$WORK/station-comparison" "$STORE/all-control-chain" trial="$WORK/station-trial"
env THOR_JOBS=1 python3 -B "$V/build.py" \
    "$WORK/engine-bin" --zero "$TRIAL"
env THOR_JOBS=1 python3 -B "$V/cycles_capture.py" run \
    "$WORK/engine-bin" "$STORE/cycles-v2" "$WORK/engine-trial" \
    --previous "$V/evidence/turbine/provenance.json" --phase-bin "$STORE/cycle-bin" --phase-matched
python3 -B "$V/controllers.py" "$V/evidence/turbine/provenance.json" \
    "$WORK/engine-comparison" "$STORE/turbine-control-chain" trial="$WORK/engine-trial"
```

These tests require the matching Vulkan host and baseline quality scorer.
If a driver or scorer changed, rebuild and replay the control under the
new environment as well. A changed image or scoring program fails the
paired comparison. Record a new baseline before comparing changed inputs,
renderer, driver or scoring conventions.

To preserve a **new** private run, use `retained.py seal ROOT SUMS INDEX
GROUP...`. Supply normalized paths relative to `ROOT`, one selection per
independent file or directory. Both manifest destinations must be new
and outside the selected groups. Review the compact index for safe names
before committing it. The runtime files stay private.

## Full-HD source-size extension

The [separate archive](evidence/scales/retained.json) preserves the
[station](SCALES.md) and [Cycles](CYCLES.md#bounded-full-hd-walk)
walks under `scales27`. Source-size directories at the archive root
are the station replays. `summary` and the `meter-*` directories hold
their verified endpoints. `cycles` contains the independent moving
engine input and reference archives. `turbine` holds the replays
and summary for those inputs. `station-bins` and `turbine-bins` retain
the complete joint histograms and provenance. Restore the shared
execution tools and station walk truth from the earlier archive, using
`station-v1`, `cycle-bin` and `station-cache/station-walk`.
The two manifests are independent so earlier hashes remain valid.

```sh
ROOT="$STORE/scales27"
env THOR_JOBS=1 python3 -B "$V/retained.py" verify \
    "$ROOT" "$ROOT/SHA256SUMS" "$V/evidence/scales/retained.json"
```

The full-HD walks retain source-identical RGB as zstd streams.
[Controller comparisons and histogram checks](MOTION_BINS.md)
consume this layout directly. If repeating the raw timing trials,
materialize each retained stream under a fresh private directory and
check its SHA-256 against the corresponding report first. The Cycles
references are hard-linked among sizes. The manifest totals count
each pathname, so the actual storage can be smaller.

The extension has 22 groups, 482 files and 2,350,985,863 bytes by
pathname. Its manifest digest is
`62e9ab1a109a5db7ab41bc284eeceeb423909acb4357ca6c982d8d972183a89b`.
`station-sites` and `turbine-sites` retain the full instance tables for
the [wire measurements](MOTION_BINS.md#measured-wire-stability).
