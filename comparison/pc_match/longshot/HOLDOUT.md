# Sealed RGSS validation

The [pilot](PILOT.md) is development material. The two later 24-frame
takes are reserved for an explicit final list. All three are prior
offline captures from the owner's installation. No new game, network
or launcher session is needed. Keep the capture packets, images, logs,
paths, private receipts and executables on the owner's machine.

[holdout.py](holdout.py) pins the three receipt hashes. The archive
directory below contains `take7`, `take8`, `take9` plus the corresponding
`pilot`, `warm1` and `warm2` directories. Each label also has a
`replay-LABEL` directory and a `LABEL-witness.json` receipt. All paths
must be direct, absolute and local. Use separate owner-only directories
for new packets and results. The commands below assume a private
`$WORK` parent and a fresh destination for each write.

## Nominate a publicly checked worker

For a post-motion contender, run [public qualification](../QUALIFY.md)
first. Bind its printed receipt, the fixed worker and the public pilot
delivery before opening a reserved take. The following example uses
two qualified workers. For one worker, omit the alternate from both
this command and the freeze. All steps run on the host.

~~~sh
L=comparison/pc_match/longshot
env THOR_JOBS=1 python3 -B "$L/delivery.py" nominate \
    "$ARCHIVE" "$WORK/nomination.json" \
    --candidate primary "$PRIMARY" "$OUT" "$RECEIPT" \
    --candidate alternate "$ALTERNATE" "$OTHER_OUT" "$OTHER_RECEIPT"
~~~

Save the printed nomination hash as NOMINATION. This CPU-only step
accepts only a verified qualification. It recomputes the development
pilot tables and checks the temporal trace, post-motion marker and
number of enhanced sources. Its archive inputs are the pilot witness
and pilot replay. It records the analysis script hashes and never
audits or runs a reserved take. Wait for a final decision on the
candidate list before any of the following steps.

## Recheck without revealing scores

```sh
L=comparison/pc_match/longshot
env THOR_JOBS=1 python3 -B "$L/holdout.py" "$ARCHIVE" audit
```

This checks the private witness hashes first. It recomputes the original
receipts from the camera packet files, isolated execution records, packed
streams, provider, controller and scorer receipts, comparison images and
consistency tables. It prints only success and the pins. No new candidate
is run and no metrics are printed.

## Lock the shortlist

```sh
env THOR_JOBS=1 python3 -B "$L/holdout.py" "$ARCHIVE" freeze \
    "$WORK/finalists" --binary primary "$PRIMARY" --binary alternate "$ALTERNATE"
```

Use between one and eight distinct trusted local Zero chain executables.
A fresh packet contains private read-only copies with their hashes, input
pins, analysis source hashes, evaluation settings and an ordered list.
Record the printed SHA-256 and the candidate list before examining either
take. Leave all existing baselines in place. Using the tool alone cannot
prove that an operator kept the inputs blind.

Check the packet against the public nomination before starting either
worker. This verifies the order, script hashes, policies and exact
executables. It reads only the packet, nomination and analysis scripts.

~~~sh
env THOR_JOBS=1 python3 -B "$L/delivery.py" check \
    "$WORK/nomination.json" "$WORK/finalists" --receipt "$NOMINATION" --commitment "$SHA256"
~~~

## Evaluate both takes together

```sh
env THOR_JOBS=1 python3 -B "$L/holdout.py" "$ARCHIVE" evaluate \
    "$WORK/finalists" "$WORK/outcomes" --commitment "$SHA256"
```

The launcher verifies the freeze, writes an opening record, runs both
takes in order and verifies the archive again. Each controller executes
in an isolated worker on color and jitter labels only. A changed metric,
candidate or archived witness fails the check. Comparison results become
available in the command output after both take summaries have been
recomputed against per-frame measurements. Interrupted work can use the
same frozen packet and commitment with a fresh output directory. Record
all attempts. Do not select new candidates after opening a take.

Interpret the [two contrast checks](SPLIT.md) separately. Both include
every control. One matches the lower of the two independent vendor
gradients. A second check matches the lowest gradient across the full set
including game, spatial, current-only and candidate outputs. A failed
match stays unavailable. No sharpening is added. Report both takes,
including the raw numbers, phase and severe tails. Neither has independent
ground truth. A lower temporal residual alone can also reflect blur.

## Prepare a motion review after both takes pass

Use the exact commitment from the freeze and the verification digest
printed by the successful evaluation. Keep the answer keys and provider
reports private. The optional final three flags request a repeat with
the current host workers and the same pinned vendor libraries.

```sh
env THOR_JOBS=1 python3 -B "$L/review_holdout.py" \
    "$ARCHIVE" "$WORK/finalists" "$WORK/outcomes" "$WORK/motion" \
    --commitment "$SHA256" --verification "$VERIFIED" \
    --bin "$BIN" --dlss "$DLSS" --fsr4 "$FSR"
```

Use direct absolute paths on local storage. The launcher verifies the
frozen plan and both result sets before and after packaging. A fresh
isolated run must reproduce each candidate's recorded RGBA stream and
temporal decisions exactly. Vendor repeats are checked separately in
`motion/private/receipt.json`. Playback always uses the three original
controls, preserving the scored frames even if a vendor repeat changes.
Each candidate and take produces a set of all six pairings among the
candidate, archived Zero, DLSS and FSR4-VK. That last track is INT8 on
NVIDIA. This test cannot establish equivalence with a stock Radeon run.

After packaging, verify that the scored worker and the independent
review repeat have matching delivery. This step rechecks both completed
takes, the sealed packet and the review's private log hashes. It emits
no assignments and opens no answer key.

~~~sh
env THOR_JOBS=1 python3 -B "$L/delivery.py" report \
    "$WORK/nomination.json" "$WORK/finalists" "$ARCHIVE" "$WORK/outcomes" "$WORK/motion" \
    "$WORK/delivery.json" --receipt "$NOMINATION" --commitment "$SHA256" \
    --verification "$VERIFIED" --motion "$MOTION"
~~~

Keep the printed digest and inspect the locked and enhanced counts
for each candidate and take. An unrequested feature has a null enhanced
count. Zero means the worker acknowledged the request and did not use
the feature. Positive counts indicate source frames on the path and
cannot establish which pixels changed or which frames reached a display.

Open only `motion/view/index.html` during review. It presents the sets
and pairings in random order with decoded RGB verified at full size.
Save one ballot per set. Use the printed review receipt for MOTION and
collect only this review's completed JSON files under BALLOTS. Keep all
paths direct, local and absolute.

```sh
env THOR_JOBS=1 python3 -B "$L/ballot_set.py" \
    "$WORK/motion" --receipt "$MOTION" "$BALLOTS"/motion-choices-*.json
```

The decoder verifies every pair with neutral labels before opening any
key. It then checks the package, keys and decoded RGB hashes again before
printing a result. A changed pixel, missing ballot or duplicate submission
fails the entire set. The viewer replays interrupted passes before enabling
voting. Optional defect checkboxes record issues separately for each side. Keep the total
missed-frame count even when a later pass succeeds. Repeat any viewing
flagged by the decoder before using its outcome.
Do not publish private game frames. Record skipped or inconclusive pairs,
the completion and review receipts, and any provider drift with the results.
The sets share controls across candidates. Count each take as one scene.

## Inspect both late cycles

Use the [score table exporter](shot_scores.py) to compare all arms
without a new render. Its pilot mode can rehearse this analysis before
the shortlist is locked. Use the second command only after a complete
verified evaluation, motion package and delivery check. DELIVERED is
the digest of delivery.json. Each destination must be fresh.

~~~sh
env THOR_JOBS=1 python3 -B "$L/shot_scores.py" pilot \
    "$OUT" "$ARCHIVE" "$WORK/pilot-scores" --receipt "$RECEIPT"

env THOR_JOBS=1 python3 -B "$L/shot_scores.py" sealed \
    "$WORK/nomination.json" "$WORK/finalists" "$WORK/outcomes" "$WORK/motion" \
    "$WORK/delivery.json" "$ARCHIVE" "$WORK/shot-scores" --receipt "$NOMINATION" \
    --commitment "$SHA256" --verification "$VERIFIED" --motion "$MOTION" --delivered "$DELIVERED"
~~~

* **scores.csv** lists every output on raw, independent-window and
  same-window measurements. The latter two use both the vendor and
  full-cohort gradient targets. The raw rows are listed once alongside
  vendor fits. Missing fits have available=0. Changes, gradients, jitter
  slope and severe rates use pairs ending at frames 16–23. The trajectory
  count, phase terms and number of tracks spanning 16 codes are over
  frames 8–23, so they include the calibration period. The 32-code
  severe rate is empty if a paired region count was unavailable.
* **pairs.csv** gives candidate minus reference, separately for each
  valid comparison. Each eight-frame rate uses the sum of both cycles'
  valid pairs. The two four-frame windows keep the same filter.
  Inspect differences in both. These windows are correlated, and
  smaller change can come from lost detail.
* **edges.csv** keeps actual event counts compared to the historical
  Zero control in the [shared edge groups](../QUALIFY.md#inspect-motion-held-objects-and-uncertainty).
  The subsets overlap. Use counts within the same target and fit.
  A group requires both that output and historical Zero to have a
  valid measurement. All three tables use registered disagreement
  between displayed frames without independent reference truth.
