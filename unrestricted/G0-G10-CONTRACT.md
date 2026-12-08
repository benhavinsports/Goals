# Unrestricted Blender G0–G10 production contract

This is the live Unrestricted G0–G10 engine. It is separate from Original G0–G18. Preserve every issued card and grade it as issued.

## Gate responsibilities

| Gate | Exclusive responsibility | Elimination decision |
|---|---|---|
| G0 — Target selection | Compare the two opposing goalies and select the weaker goalie to attack. Actual credited goals conceded are the primary weakness signal. Use the target goalie's own concession profile only to resolve equal totals. Do not compare team defenses here; that belongs to G6. | Select exactly one attacking side. Only that side enters G1. Never carry both sides. |
| G1 — Eligible population | Enumerate the complete available skater pool on the one G0-selected attacking side, with official NHL roster identity and RotoWire projected/confirmed status. | Only the complete selected-side population enters G2. |
| G2 — Shooter archetype | Establish each player's own scoring archetype from their own credited finishing events. This is independent of tonight's goalie and does not change with the opponent. | A documented shooter archetype passes. A source-complete absence of an identifiable scoring archetype is eliminated. Incomplete source coverage is pending research. |
| G3 — Handedness | Compare the candidate's independently sourced shooting hand with handedness on credited goals conceded by the G0 target goalie. Never self-compare. | A documented hand alignment passes. A complete concession-hand sample with no match eliminates. Missing hand evidence is pending. |
| G4 — Finishing mechanism | Match the player's independently established finishing capability to the G0 target goalie's independently established finishing-action/net-entry vulnerability. This is capability versus vulnerability, not historical head-to-head. | A matching action and target concession passes. A complete, non-overlapping capability/vulnerability comparison eliminates. |
| G5 — Opportunity access | Establish whether today's sourced line/unit deployment gives the candidate access to the aligned scoring situation. Deployment is access, not proof of finishing ownership. | A documented current route/unit assignment passes. A complete current deployment census with no access eliminates. |
| G6 — Defensive interaction | Check whether the opposing team concedes credited goals to the aligned finishing archetype and shooting hand from the prior gates. Do not require an identical play, play origin, setup, net-entry location, or conceding goalie. | A sourced matching defense concession passes. Eliminate only after a complete comparison shows no match; incomplete evidence remains pending. |
| G7 — Puck creation | Trace the exact credited setup-to-finisher chain, including a current setup teammate's credited assist or a documented self-created/rebound route. | A supported creation chain passes. A complete event with no matching creation route eliminates. |
| G8 — Finishing ownership | Separate the credited goal finisher from setup/assist-only participants; retain shared finishing only where the event and current role support it. | A documented finishing owner passes. A setup/assist-only role is eliminated. |
| G9 — Collective resolution | Compare only G0–G8 passers across the slate. Preserve evidence differences and direct challenger comparisons. Unrestricted may select multiple players from one game. | Resolve exactly three or four recipients only from the surviving pool; no odds, star bias, recency shortcut, shot-volume ranking, or arbitrary cutoff. |
| G10 — Core assembly | Assemble the exact G9 identities once. | No reranking, manual substitution, or filling vacant slots. |

## Sequential execution contract

- Every gate is an actual sequential eliminator. Only G0/G1 survivors enter G2; only G2 PASS candidates enter G3; only G3 PASS candidates enter G4; and so on through G8. A player eliminated or pending at one gate must not appear in any later gate's records.
- Each gate records its entering candidates, PASS decisions, ELIMINATED decisions, PENDING research items, evidence references, and reason.
- PASS means the gate's own defined alignment is supported and the player advances.
- ELIMINATED means complete, source-backed evidence establishes that the player does not meet that gate's defined alignment.
- PENDING means the gate's required source evidence has not been established. Pending is neither a pass nor an elimination and must not be silently advanced. The collector must continue its source research.
- Gates do not repeat one another's work. G2 establishes the player's archetype without looking at tonight's goalie. G4 performs the capability-to-goalie-vulnerability match. G0 selects the goalie and never evaluates team-defense breakdowns. G6 owns team-defense interaction.
- No skater needs to have scored against tonight's exact goalie. A skater's archetype and finishing capability are established independently, then matched to the target goalie's vulnerability.
- Use actual credited goals and documented finishing mechanisms. Do not use shots, attempts, saves, save percentage, odds, star status, or recent goal streaks as substitute evidence.
- Projected and confirmed inputs remain separate. Use RotoWire for projected/confirmed lineup and deployment inputs, joined to official NHL roster/player identity. Do not use NHL article projections.
- G9 receives only G8 passers. It has no one-player-per-game quota and a maximum Core size of four. Do not resolve incomparable evidence with a date/recency tie-break.
- The production output must include per-gate progression counts. A repeated 209-player record count at G2–G8 is proof the sequential eliminator is not executing.

## Source ownership

The file unrestricted/gate_collectors.py defines separate source ownership for G0–G8. Those source adapters must be registered and wired into the live runner; a source-plan declaration alone is not a live collection. Every record must carry its source URL and observation timestamp. Source failure at one gate is local to that gate and cannot be converted into a negative player finding.

## Production command

    python -m unrestricted.run_from_nhl YYYY-MM-DD --mode projected --lookback 60

The final output must contain the dated source snapshot, complete G0/G1 census, sequential G2–G8 traces, G9 comparison, exact G10 assembly, and gate progression counts. A Core is not certified when any required gate is pending, when any downstream gate contains a player who did not pass the previous gate, or when G9 does not resolve three or four recipients. Postgame facts are for grading and audit only; they never change the frozen pregame selection.
