# Goal Scorer DNA v1

## Official pregame workflow

The scheduled and requested Unrestricted workflow runs with `--apply-goal-scorer-dna`. The flag requires a pregame snapshot and the published Master Ledger receipt, and records a DNA execution receipt and input digest. Gate 9 can use a unique DNA alignment to make its real matchup decision only for a candidate already carrying a complete native scoring route. The DNA pair must independently support the same goalie, lane, finishing action, confirmed historical net-entry side, and strength. It cannot resurrect a player lost before G8 or override a different route. Ties and no matches use the native decision. G10, publication requirements and issued cards are unchanged. The Gate 0 lane rule is not changed here.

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
