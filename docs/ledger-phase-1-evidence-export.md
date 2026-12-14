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
