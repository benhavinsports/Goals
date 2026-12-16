# ARCHIVED — November 24 experimental baseline

**Historical record only. Not an active execution contract.** Current live authority: [G0–G10 contract](G0-G10-CONTRACT.md), [Ledger cutover](LEDGER-CUTOVER.md), and [execution instructions](../AGENTS.md).

This is the November 24 no-mandatory-exclusivity experiment, not the earlier November 19 exclusive-route rule. These are functional stages of the reconstruction, not a claim that the legacy G0–G18 and overlay have been executed or replaced.

| Stage | Function |
|---|---|
| U0 | Receive eligible projected/confirmed roster and opposing goalie identifiers. No game/team quota. |
| U1 | Read only historical events dated before the target slate. |
| U2 | Classify goal locations with goal_zone. |
| U3 | Calculate each goalie's zone concession rate relative to the remaining league sample with vulnerable_zones. |
| U4 | Build each player's own credited-goal zones and EV/PP/SH routes; build opposing goalie conceded routes. |
| U5 | Intersect player and goalie routes, require goalie vulnerability and EV or available PP deployment. |
| U6 | Use the maximum own credited goal count in an aligned zone. No mandatory exclusivity, assists or shooter shot-volume ranking. |
| U7 | Select three highest aligned counts across the entire eligible pool; stable input order for ties, boundary ties disclosed. |
| U8 | Grade three frozen selections against actual scorer names: 3/3 WIN, otherwise LOSS. |

The CLI takes ledger JSON, roster JSON and slate date. It does not collect live inputs, confirm rosters, persist authoritative locks or enforce puck-drop timing itself. A caller must supply these. No production workflow changes are included in this commit. The historical event source used for the Nov 24 card ended Nov 18. The card was not verified frozen before puck drop and is not prospective proof. The exact reconstructed functions use actual goal counts, not invented statistical weights; goalie vulnerability is based on relative concession rates. No guarantee of future scoring.

November 24 fixture: Draisaitl 10, Podkolzin 5, Eichel 5. The result is an experimental output, not a certified legacy gate run. 
