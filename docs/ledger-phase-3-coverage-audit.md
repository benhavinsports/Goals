# Phase 3: card coverage and source review

Run after assembling the Phase 2 preview for the same dated Ledger:

```sh
python -m nhl_true_blender_engine.ledger_coverage_audit enriched-preview.json player-ledger.json coverage.json
```

The population is the supplied snapshot's active-season roles, not a live roster.
The report distinguishes a missing card or field, a card with no credited-goal
sample, undocumented event evidence, and disputed evidence. Each event/field
review is queued once across shooter and goalie cards. Dated deployment and
starting goalie context is reported separately, not treated as slate-wide or current.
This is a read-only coverage audit, not automated recovery or a Blender gate.

For the December 14 snapshot, the isolated integration of the #28 saved-scouting
handoff with #29 retained all 3,329 officially verified goals. The input scouting
snapshot and its archived copy matched byte for byte. Joining the dated Dec. 12
run recovered saved scouting evidence on 327 additional current-season goals.
The resulting audit covered all 826 active-season skaters and 81 goalies.

## Recovery batch 1: previously archived NHL play-by-play

```sh
python -m nhl_true_blender_engine.ledger_recovery_batch coverage.json player-ledger.json \
  NHL_Gamecenter_Verified_2026-12-14.zip recovery-batch.json
```

The batch checks the archived body digest and matches the credited event, scorer,
goalie, date, period, and clock. Official tip-in/deflected goals against a goalie
document a deflection, not a shooter archetype or net-entry target. A goalie
target is not applicable only when official credit and the defending side's
goalie flag both indicate an empty net. Existing disputes stay open. The output
keeps the original queue intact and includes evidence receipts plus the smaller
remaining queue. It is not a published Ledger or a change to the runner.

## Recovery batch 2: conflicting descriptions of the same finish

```sh
python -m nhl_true_blender_engine.ledger_recovery_reconciliation \
  recovery-batch.json player-ledger.json joint-scouting-receipts.json \
  NHL_Gamecenter_Verified_2026-12-14.zip reconciliation.json
```

Supply the same joined scouting receipts used to build the queue, including any
archived runner additions. A single goal can be both a slap shot (release) and
a one-timer (timing), or a backhand (release) and a put-back (rebound finish).
Only reconcile when the official event confirms the release and two separately
sourced NHL observations are tied to the same goal, scorer, goalie, and date.
The result preserves both original claims and receipts. Two competing release
labels, a third competing claim, or an unverified match stays open. This records
evidence dimensions, not a new Blender gate or a live Ledger change.

## Recovery batch 3: distinguish the credited touch from the setup

Reopen the exact 14:34:09 UTC Ledger from [Pages artifact 16764400734](https://github.com/benhavinsports/Goals/actions/runs/49310229621/artifacts/16764400734) and verify its ZIP SHA-256 `de67d2d5b252228ff9ca63edee69e4f9798a121a156db8016a81d3fd54f71fc9`. Append only the existing goalie concessions and skater goals from the separate `scouting-ledger.json` member of [Dec. 12 archived inputs](https://github.com/benhavinsports/Goals/actions/runs/48987875845/artifacts/16621928707), SHA-256 `677835deba87409d9f3476ddaa9a923bd1c35e41363bb3809cf959fbfebdb8a5`, to corresponding NHL cards in a working copy. Deduplication is performed by the Phase 1 join; retain both source annotations in that command. Use the verified gamecenter manifest, and rerun the Phase 2 preview/context, Phase 3 audit and Batches 1–2 in order.

That reconstruction reproduces all 10,572 initial event/field/state keys, all 45 prior dispositions, and all 10,131 resulting event/field/state keys. The observations were assembled again from the archived run, so the new sidecar hash `bac9a2e8784c316873b754ddb45179197d0fb1ea96f652c0209d51fa4f9dee62` differs from the originally saved Batch 2 hash. Preserve both; do not claim byte identity of the two inputs.

```sh
python -m nhl_true_blender_engine.ledger_recovery_touch_review \
  original-batch2.json replayed-batch2.json replayed-scouting.json \
  player-ledger.json NHL_Gamecenter_Verified_2026-12-14.zip \
  data/ledger-credited-touch-review-2026-12-14.json batch3.json
```

Only six exact credited touches are accepted. Prior assertions and their evidence IDs remain in the output; none of the other 31 disagreements are closed. Timing, release, and a rebound/redirect finish are recorded separately where supported. The report is a draft evidence adjudication, not a gate, pick, deployment, or change to the original audit.

## Recovery batch 4: keep the following touch separate

Rerun the Batch 3 command with the new review as the positional review file;
add these options to replay and cryptographically verify the previous report
before reviewing any remaining row:

```sh
--prior-review data/ledger-credited-touch-review-2026-12-14.json \
--prior-report-sha256 a70dc4b8573b2411ed4bb46ef267d9639b56d955a3c46b8dc092a87bd7b67b2a
```

The new review file is `data/ledger-credited-touch-review-batch4-2026-12-14.json`.
Seven disputes have exact independent evidence separating the credited
shooter’s release or one-timer timing from an opposing defender’s redirect,
a preceding pass, or the finish on a different goal in the same recap. An
official release label is recorded separately from timing where the text
does not establish the mechanical release type. Unresolved snap/wrist,
shot-origin and net-entry claims are not silently adjudicated. Olen
Zellweger’s clip confirms a defender touch, but the recap’s wrist label
still differs from the Gamecenter snap label; that case stays open.
