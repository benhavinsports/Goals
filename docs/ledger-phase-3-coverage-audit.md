# Phase 3: field coverage and reconciliation audit

This is a read-only platform QA layer over the Phase 2 preview. It does not edit evidence, fill gaps, fetch new sources, or change Blender selection logic.

```sh
python -m nhl_true_blender_engine.ledger_coverage_audit cards-preview.json coverage-audit.json
```

For each player/goalie role card, the audit reports explicit states for identity, position, handedness, credited events, all eight scouting dimensions, and the existing EDGE, MoneyPuck, lineup, deployment, and goalie-start context groups. States distinguish populated, verified zero, not applicable, not collected, conflicting, and unavailable where supported by the upstream contract. It does not convert missing annotations into a negative fact or count a disputed value as confirmed.

The reconciliation pass checks profile-to-event links in both directions, verifies that each linked event belongs to the NHL player ID on the card, and flags event receipts that are not archive-verified. Empty-net goals may have no goalie profile link; this is not treated as a missing goalie record.

The output is deterministic for an identical preview. It is a QA report, not a production publication or gate input. Freshness and source-specific coverage thresholds remain explicit follow-up work: the current Phase 2 context export does not yet carry reliable observed-at metadata for every handedness and profile field, so this audit does not invent it.
