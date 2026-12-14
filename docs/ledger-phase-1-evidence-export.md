# Phase 1: NHL identities and official goal receipts

This first slice reads an existing player-ledger snapshot. It does not fetch new data, rebuild the card compiler, publish a Ledger snapshot, or touch the Blender runner. Follow [the shared implementation tracker](https://github.com/benhavinsports/Goals/issues/24) for the Phase 0 inventory and evidence work.

```sh
python -m nhl_true_blender_engine.ledger_identity_evidence player-ledger.json evidence-v1.json
python -m nhl_true_blender_engine.ledger_identity_evidence next-player-ledger.json evidence-v2.json --previous evidence-v1.json
```

- Stable identities: `nhl:player:<id>` and `nhl:game:<gameId>:event:<eventId>`. A name change is not a new player; a scoring correction is not a new goal identity.
- Event receipts retain the original Ledger event row, exact origin feed and event keys, the observed timestamp, and a content hash. Duplicate copies on skater and goalie cards count once. Changed observations accumulate under the original event identity and conflicting scoring facts are flagged.
- The original Ledger snapshot remains untouched. The exporter requires a new output file and checks goal counts against the existing official season coverage before writing.
- The archived raw value here is the normalized Ledger row, not the original HTTP response; its hash describes only that row. A missing retrieval timestamp is not inferred from an observed timestamp. The next slice can link this export to upstream payload archives and extend it to non-goal evidence after the inventory confirms their source contracts.

## Original NHL response archive (opt-in, separate from production)

```sh
python -m nhl_true_blender_engine.ledger_gamecenter_archive evidence-v1.json nhl-gamecenter-archive
```

The archive reuses the official Ledger collector's scoring reconciliation. It fetches each game once, saves the exact response body under its SHA-256 hash, and writes a manifest linking each immutable Ledger receipt to the response by game and event ID. Matches, changed facts, absent events, and failed requests are distinct outcomes; the command exits nonzero unless all requested receipts match. The manifest survives partial network failures for investigation. Run it with a new destination; it does not rewrite prior captures.

These are **new retrievals of official historical game records**, not proof of which response bytes were originally used to populate an older Ledger snapshot. The separate retrieval timestamp and link keep that distinction. No production collector, runner, site, or Blender gate is changed. Store the archive separately from Git; only the code and tests belong in the draft.

## Carry forward existing scouting notes

```sh
python -m nhl_true_blender_engine.ledger_scouting_receipts player-ledger.json \
  nhl-gamecenter-archive/manifest.json scouting-receipts.json \
  --annotations data/ledger-goal-clip-evidence-2026-27.json \
  --annotations data/scorer-archetype-annotations-2026-12-13.json
```

The sidecar also reads existing skater and goalie scouting notes from the published Ledger. A link requires the same game, event, credited scorer, goalie and game date, plus a verified upstream response match. It retains the original note and its existing provenance, never labels an annotation as an official NHL finding just because the event is official, and reports disagreement without picking a winner. Earlier seasons and mismatched records are kept separately, never transferred onto a current-season goal. Supply a previous sidecar with `--previous` to carry notes forward if a later input omits or replaces them. This is separate from the runner handoff in PR #26.
