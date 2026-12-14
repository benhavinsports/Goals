# Phase 2: evidence-backed player and goalie cards

This isolated compiler uses three artifacts from the **same snapshot**: the existing Ledger, Phase 1 scouting receipts, and the NHL response archive manifest. It has no write path to the live Ledger, site, or Blender runner.

```sh
python -m nhl_true_blender_engine.ledger_profile_compiler \
  player-ledger.json scouting-receipts.json nhl-gamecenter-archive/manifest.json cards-preview.json
```

Each permanent NHL ID has separate skater and goalie sections where applicable. Both ends of a goal use the same official event ID, so profile views never double-count it. Each card tracks its recorded goal sample and, per scouting field, counts source-backed, disputed, and not documented events. No recorded goal sample is distinct from a sample with missing evidence. Disputed values remain visible with their sources but do not contribute to documented category counts. Older-season notes and identity mismatches do not appear as current-season facts. Official credit and source-backed scouting interpretation remain separate.

This slice does not yet compile dated lineups, deployment, EDGE or MoneyPuck identity evidence, change production publication, or test the runner handoff together with #28. A profile with a name is not a fully covered card.
