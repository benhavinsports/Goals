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
