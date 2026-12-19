# Goal Scorer DNA v1

## Official pregame workflow

The normal workflow loads one dated Master Ledger/DNA event index before G0. Both the collector and engine use the same cut-off. For G0, if both goalies have exact credited concessions tying an origin lane to a finish and net-entry target, the existing zone comparison operates on those corroborated lanes. A rink location by itself is not a finishing mechanism. Sparse profiles retain the existing comparison; no new eligibility gate is introduced.

G1 includes the full eligible attacking roster. The same credited identities are available at G2–G8, alongside the native gate evidence. G4 can read an exact, current-season own goal in the chosen lane when the aggregate is missing or predates that credited event. Historical evidence does not confirm today's deployment, creation or finishing ownership; those checks remain native. G9 evaluates the DNA context for all G1 players, but only a unique DNA alignment corroborating a fully linked native scorer route can change a matchup result. A missing or tied DNA conclusion does not veto native decisions. G10 preserves exactly G9's decision. Receipts pin the original ledger and inputs and trace the credited events. This changes no issued cards and does not certify sporting improvement.

## Standalone historical comparison

In the Unrestricted runner, use the same pregame snapshot as the native pass:
```sh
python -m unrestricted.run_from_nhl YYYY-MM-DD --goal-scorer-dna-output path/to/new-dna-result.json
```
The option writes a separate result. The native response, scheduled default, Ledger, published cards, and native gates are unchanged. There is no auto-publish path for this result. The alternate is not certified as an improvement. Three historical matchup decisions changed; only one added a scorer, without improving the Core. On the Dec. 19 blind comparison, no match qualified to override the native choice. Do not retune against the outcome of a holdout.

To reproduce using frozen pregame inputs, making no live query:
```sh
python -m unrestricted.goal_scorer_dna ledger.json roster.json --output path/to/new-dna-result.json
```

The two paths use the same DNA adapter and selector. It reuses G0–G3, checks a distinct credited shooter event and goalie concession against the same archetype, handedness, action, release zone and strength, and requires dated current finishing access at that strength. A unique alternative can change the matchup choice without claiming that it passed native G4 or G8. Unknown or tied routes retain the native result. No manual tie-break or Core fill. Historical evidence is never described as proof of current puck creation or defensive exposure. The output records both choices and the source-event pairs, plus the two input records' combined digest and code version digests.
