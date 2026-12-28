# Private temporal diagnostics

This opt-in Linux experiment instruments a release build already made by
the owner. It changes two host translation units in an isolated scratch
directory. It never modifies the installed program or cache. The build
scripts here contain no game data, renderer source, runtime or executable.
Keep all resulting files, paths and logs private. Use a local build that
the owner already has permission to run.

The [first paired result](PILOT.md) includes the input and replay
identities, stability measurements and their limitations. [Dispatch
timing](TIMING.md) reuses the same checked inputs and provider binaries.
The [controller check](SPLIT.md) measures phase variation and large motion
residuals before and after matching edge contrast. The [Cycles
cross-check](ENGINE.md) repeats it with a supersampled reference.

## Build checks

The supported local builder release is `nightly-1227-568c1307`. Set `L` to
this source directory, `SOURCE` to the selected release's source directory
in the builder cache, `BUILD` to that build's `build/` directory and `WORK`
to a fresh private directory outside any checkout or install. `LVP` is
the lavapipe Vulkan ICD JSON path. Start from the Thor worktree.

```sh
umask 077
export TMPDIR="$WORK"
env THOR_JOBS=1 python3 -B "$L/verify.py" "$LVP" --source "$SOURCE"
env THOR_JOBS=1 python3 -B "$L/relink.py" "$SOURCE" "$BUILD" "$WORK/objects"
```

The 14 lavapipe checks use synthetic inputs. They check the active rectangle
in a padded image, packed B10G11R11 and RGBA16F pixels, signed RG16F motion,
D32 values in R32F, subpixel displacement signs, and reverse-order completion.
Input textures are overwritten before the output copy and the output is
overwritten afterwards. The verifier compares all active bytes. Rejection
tests cover gaps, resets, a wrong phase, an unsupported mode, a failed
provider evaluation, incomplete GPU work and stale or unsafe destinations.

The compiler and linker are the hash-pinned ones from the owner's build.
The two original translation units must reproduce their objects byte for
byte, with all 1,930 recorded inputs and both command templates pinned.
The renderer control links byte for byte from 270 objects. For the 621-object
host control, the first 67,731 profiled text symbols differ in order, and
the text segment is 640 bytes smaller. The script pins that separate digest
and verifies the names, types and sizes of all 556,863 defined symbols.
Both diagnostic links retain the original filesystem wrappers, dynamic
dependencies, link flags and all exports (13,381 and 43). The checked
controls are removed after verification. Build results stay private.
None of these checks starts the game, launcher or builder.

## Capture contract

The unmodified host decides whether a projection is eligible. Only after
that decision can the diagnostic select `rgss` or `off`. The `native` mode
uses the original pattern. For RGSS the picture moves by the same four
phases as Zero's jitter assist. The renderer independently measures the
actual offsets through the camera uniform. Recording starts at phase zero.

The capture point is the successful native DLSS evaluation before the HUD.
Only the tone-mapped, square-root encoded LDR path is eligible. The images
are the active rectangle of the renderer's actual provider color, depth
and motion inputs, and the provider output. Motion combines camera and
available skinned draws in input pixels toward the preceding frame, with
jitter removed. It can miss transparent surfaces and other dynamic objects.

Use a fresh mode-0700 directory. The diagnostic writes at most 32 frames
or 1 GiB total, with at most 256 MiB of outstanding staging buffers. Each
packet has one ASCII header line followed by tightly packed input color,
R32F depth, RG16F motion and output color. Both colors use the recorded
Vulkan format. The marker `capture.done` requires all evaluations, GPU
retirements and packet writes. Discard incomplete takes. Byte-for-byte
replay needs separate checks whenever color quantization, transfer,
camera, exposure, preset or history differ. The live provider output
is a comparison image and cannot serve as independent ground truth.

## Offline operator

The default operation is a mount audit with no GPU device, game or builder
launch. Set `GAME` to the existing local folder from that same build and
`BUILDER` to its original builder executable. Use absolute paths, including
a private mode-0700 `WORK` outside any installation, cache or repository.

```sh
env THOR_JOBS=1 python3 -B "$L/isolated.py" \
    "$GAME" "$WORK/objects" "$BUILDER" "$WORK/audit"
env THOR_JOBS=1 python3 -B "$L/isolated.py" \
    "$GAME" "$WORK/objects" "$BUILDER" "$WORK/gpu" --mode gpu
```

The first check verifies the 57 original manifest entries, the builder,
the diagnostic pair and the installed NGX and SDL libraries. Bubblewrap
creates a new network, PID, mount, user and IPC namespace, removes
capabilities and denies nested user namespaces. The only network interface
is private loopback with no route. There is no host display, desktop, bus,
audio or input socket. The original data tree and single required local
content file are read-only. The loader runs with an empty home on tmpfs.
Only the new, dedicated capture/cache directory is host-writable.

The second check adds just the NVIDIA device, control and UVM nodes and
read-only module, PCI and CPU information. A headless Vulkan program checks
the discrete NVIDIA card and required extensions. The driver needs its
module information even with no window or modeset access. NGX also needs
the public CA bundle mounted read-only at the standard system location to
validate its signed runtime offline. Keep all these checks enabled.

Only an explicit take launches the builder's normal developer workflow.
It keeps Longshot's own strict Landlock and seccomp sandbox, runs muted
without a display, and uses a new blank profile and temporary save path.
The controller input option is scoped to this one process. Its clock
advances with presentations so long shader compilations do not consume
scheduled presses. The optional story skip is an ordinary Plus and A
request. Some openings still play in full. The supervisor only sends
the documented quit command over a private local socket at completion,
on rejection or at the watchdog. A failed quit invalidates the take.

```sh
env THOR_JOBS=2 python3 -B "$L/isolated.py" \
    "$GAME" "$WORK/objects" "$BUILDER" "$WORK/rgss" --mode take \
    --new-game --skip-story --seconds 780 --frames 24 --skip 64 --pattern rgss
```

The watchdog allows 15–900 seconds inside the namespace. Stop conditions
also include 6.75 GiB of sampled resident memory and 2.25 GiB on disk for
the private cache. These polls can miss transients. The boot skips bulk
precompilation and lets the driver compile on demand. A cold start may
time out. A prior completed or gracefully timed-out isolated take with
confirmed provider can seed a retry using `--warm-from "$WORK/rgss"` with
a new output name. Only same-test Vulkan play cache files and their stamp
are reflinked, with separate inodes and digest checks. A desktop cache from
a different driver is ineligible. No cache is changed in place.

The game can make ordinary saves in its disposable profile. They vanish
with the namespace. Captures, driver caches, prompt caches, receipts and
private logs are sensitive and stay outside the repository. Do not upload
them. If sharing results, use only numerical summaries and hashes.

## Matched replay

Use the [PC build procedure](../README.md) to create `BIN` with both
workers, a frozen Zero chain replay and the recenter executable. The
native Linux DLSS SR runtime must match the signed version in the game.
`FSR` is the locally verified 4.1.1 INT8 Vulkan compatibility library
with its verification receipt. Vendor binaries and SDKs remain local.

```sh
env THOR_JOBS=1 python3 -B "$L/verify.py" \
    "$LVP" --source "$SOURCE" --workers "$BIN"
env THOR_JOBS=1 python3 -B "$L/pack.py" \
    "$WORK/rgss" "$WORK/input"
env THOR_JOBS=1 python3 -B "$L/compare.py" \
    "$WORK/input" "$BIN" "$DLSS" "$FSR" "$WORK/replay"
```

`pack.py` checks the actual projection, near and far distances, vertical
FOV, measured picture displacement, serials, allocations and motion flags.
The live provider sees the game's own warm history and square-root LDR
color encoding. Squaring and encoding both color streams in eight-bit
sRGB puts comparison images in one domain. Replays begin with empty
history, nominally 60 Hz. They share the same active input crop, motion
toward the previous picture without jitter and reversed finite depth.
Only the two providers receive motion and depth. Each GPU process runs
offline in a fresh namespace. The compositor gets two mounted input files
only, the RGBA data and measured four-phase ledger.

Repeat `--candidate PATH` on `compare.py` to test additional local
`chain_replay` executables on the same RGSS take. Each arm runs twice by
default. The report requires byte-identical output and matching provider,
settings, lock and verdict traces across repeats. Only one image stream
per arm is retained. An `off` take permits the spatial compositor and
two diagnostic zero-jitter provider runs. A `native` take permits only
the two providers. Independent boots can have different simulation time
and camera positions. Never treat them as a paired reference.

`consistency.csv` stores per-frame luma measurements on a common mask.
For each output center, sample the nearest active motion and depth using
the measured current displacement. Scale that flow into output pixels.
Bilinearly sample the previous output, with no jitter added to the flow.
At the previous input coordinate use its own displacement to select the
nearest depth. Drop out-of-bounds pairs and pairs whose recovered view
distances differ by over 5%. This approximates visibility. Skinned draws,
lighting and camera motion along the view axis can still confound it.

The JSON reports mean absolute luma change, its rounded-code 95th percentile
and fraction at least 16 codes, plus local right/down gradient and absolute
difference to the live provider on those same centers. Luma uses Rec. 601
coefficients in sRGB code space. The first window starts with pair 0→1
and the second with 7→8. Still means motion below 0.1 output pixel and
moving means at least 0.25. Both smoothing and lower true motion can
reduce temporal change. None of these diagnostics measures fidelity to
independent truth. No GPU time comparison should use capture readbacks.

### One additional controller

This fast path only launches the selected Zero binary and the earlier
verified metric binary. Set `CANDIDATE` to the candidate's direct local
path. Keep the original replay's `report.json`, `consistency.csv` and
`consistency` next to each other. Choose a fresh output for each run.

```sh
env THOR_JOBS=1 python3 -B "$L/score_zero.py" \
    "$WORK/input" "$WORK/replay" "$CANDIDATE" "$WORK/new"
```

The output includes the late-window values, deltas from the earlier Zero
run, the locked-frame count and the sign and size of the differences
over consecutive four-frame blocks. The last partial block, if any, is
included. The detector trace packs the winning support in whole percent
and runner-up in the fractional part. The two mean percentages are
approximate because of FP16 storage and printed rounding. These are phase
votes, separate from statistical confidence intervals. Frame blocks within
one camera move are correlated. The default deletes only the fresh output
image after recording its digest. Use `--retain` to keep it.

## Offline blind review

Recheck the complete take, then package its three cold-start replay
streams in an owner-only directory. The browser view plays directly
from disk. Each PNG is decoded and compared byte for byte to the
original RGB. The randomized answer key stays outside the view.

```sh
env THOR_JOBS=1 python3 -B "$L/receipt.py" \
    "$WORK/rgss" "$WORK/input" "$WORK/replay" "$WORK/receipt.json"
env THOR_JOBS=1 python3 -B "$L/blind.py" \
    "$WORK/replay" "$WORK/receipt.json" "$WORK/view"
```

Open `view/index.html` without looking at the key. Save one completed
ballot locally and set `BALLOT` to it before revealing the identities.

```sh
python3 -B "$L/../ballot.py" "$WORK/view-key.json" "$BALLOT"
```

For a two-way comparison against the original Zero, run `score_zero.py`
with `--retain` and pass `--candidate "$WORK/new"` to `blind.py` with
a fresh output directory. Add `--four` for all six pairs against the
reference, new Zero and integrated providers. Each pair requires an
uninterrupted normal-speed pass on each side. A successful package only proves reproduction
and pairing. It conveys no human preference.

For the three retained campaign takes, use the [owner archive audit and
frozen shortlist](HOLDOUT.md). The two later validation takes remain
separate from pilot development.
