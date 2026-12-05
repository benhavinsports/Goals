# Unrestricted Blender G0–G10 contract

This is the current methodology, not a claim of live implementation. The November 24 experiment in `GATES.md` and the frozen three-gate work in `v3/` are archival and are not selection authorities. Preserve issued cards and grade them as issued.

| Gate | Exclusive responsibility |
| --- | --- |
| G0 Target selection | Compare each matchup's opposing goalies by distinct, credited finishing-action/net-entry concession routes; if route counts tie, compare distinct net-entry target zones. Select only the side facing the broader demonstrated concession profile; a complete tie remains unresolved. No goal totals, shots, odds, or carrying both sides. |
| G1 Eligible population | Enumerate every available skater on the single G0-selected attacking side only; distinguish projected from confirmed and retain the complete pool, including depth skaters and defensemen. |
| G2 Shooter archetype | Develop each skater's finishing profile from actual credited goals in the matchup's context. |
| G3 Handedness | Interpret shooting orientation relative to the scoring route and net exposure. |
| G4 Finishing mechanism | Relate the skater's finishing action to how the opposing goalie was actually beaten. |
| G5 Deployment | Determine whether today's documented assignments give the player access to that action. PP1 or top-line status alone is not finishing ownership. |
| G6 Defensive interaction | Connect the opponent's coverage and breakdowns to that route, separately from goalie exposure. |
| G7 Puck creation | Identify supported self-created or teammate-created opportunities. Do not invent future plays. |
| G8 Finishing ownership | Compare who can finish each route, who facilitates, and what competing or independent routes remain. |
| G9 Collective resolution | Consider all G0–G8 candidates together and identify three or four recipients with comparative reasoning. Compare corroboration only between matching scoring-route identities (action, net-entry target, creation, origin and defensive breakdown); evidence on one route cannot defeat a different route. |
| G10 Core assembly | Assemble G9's exact decisions once, without re-ranking or filling vacant slots. |

Carry one cumulative, revisable conclusion per player through G0–G8. Treat missing evidence as unknown, not a negative finding or an automatic player veto. Do not add per-gate pass/fail filters, numeric weights, odds, star bias, a requirement to have scored an identical goal before, or mandatory teammate exclusivity. Actual credited finishing actions and actual goalie concessions are the evidence; attempts, saves, and shot-origin zones cannot establish net-entry exposure. Freeze before puck drop; use postgame facts only for grading and audit.

A pregame replacement must document the new pregame observation, affected gate conclusion, comparison to the outgoing skater's independent routes, and why the collective conclusion changed. Do not rewrite or backdate an issued card.

## Snapshot runner

`python unrestricted/run_g0_g10.py ledger.json roster.json YYYY-MM-DD` evaluates the supplied evidence and emits all 11 gate traces, unresolved evidence, and either one three- or four-player Core or no Core. The legacy `unrestricted_blender.py` CLI remains diagnostic. The runner is separate from the Official NHL acquisition adapter and from freeze/publication, which must independently verify provenance.

The ledger includes `as_of`, `mode` (`projected` or `confirmed`), sourced `slate` (date and complete `game_ids`), and sourced `games` (game_id, date, start_utc, home_team, away_team, home_goalie, away_goalie, home_skater_ids, away_skater_ids, mode). Each sourced record has `source` and timezone-aware `published_at`. Confirmed mode requires explicit `confirmed: true` on game and skater records. The roster contains sourced game_id, team, player_id, player, goalie, shoots, and mode. Keep the two modes' snapshots separate.

History includes explicitly credited dated events with gameId/eventId, shooterId and goalieId, and, where documented, finishingAction, goalieTarget, delivery, againstTeamId, opportunityOrigin and defensiveBreakdown. Coordinates, generic shot types, saves, and uncredited events do not establish those fields. Today's sourced opportunities tie a current finishing role to a team, unit, game, exact action and relevant target, shooting orientation, creation and defensive context. Today's sourced deployments identify the skaters occupying those roles. Assistant-inferred role assignments or postgame observations are not records of deployment.

G0 compares the two opposing goalies by distinct credited finishing-action/net-entry concession routes without using goal totals. It selects only the attack side facing the goalie with more distinct routes; if route counts tie, it compares the number of distinct net-entry target zones. A complete tie remains unresolved, never both sides. G1 then enumerates the full available skater pool on that selected attack side only. A supported route need not be an exact recreation of the player's past goal. G2–G8 are independent evidence responsibilities, not repeated pass/fail filters: archetype, handedness/orientation, finishing mechanism, deployment, defensive interaction, puck creation, and finishing ownership each retain their own sourced observations and unknowns. G9 compares all eligible player records and does not resolve missing challenger evidence, an unsupported cardinality or a shared assignment by choosing a name arbitrarily. Its dominance comparison is route-specific: action, net-entry target, creation, origin and defensive breakdown must match before corroboration axes can be compared. A player supported on one finishing route cannot eliminate a challenger supported on a different route. The runner's certification is explicitly scoped to the supplied snapshot, not verification that a live source was acquired or prediction performance. Missing live sources must be resolved before issuing any live Core, not hidden by a rewrite or by substituting an archived card.
