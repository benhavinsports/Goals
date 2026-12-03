# Unrestricted Blender G0–G10 contract

This is the current methodology, not a claim of live implementation. The November 24 experiment in `GATES.md` and the frozen three-gate work in `v3/` are archival and are not selection authorities. Preserve issued cards and grade them as issued.

| Gate | Exclusive responsibility |
| --- | --- |
| G0 Target selection | Compare goalie-specific credited concessions and select one attacking side per game. Do not carry both sides into G1. |
| G1 Eligible population | Enumerate every available skater on the selected attacking side; distinguish projected from confirmed. |
| G2 Shooter archetype | Develop each skater's finishing profile from actual credited goals in the matchup's context. |
| G3 Handedness | Interpret shooting orientation relative to the scoring route and net exposure. |
| G4 Finishing mechanism | Relate the skater's finishing action to how the opposing goalie was actually beaten. |
| G5 Deployment | Determine whether today's documented assignments give the player access to that action. PP1 or top-line status alone is not finishing ownership. |
| G6 Defensive interaction | Connect the opponent's coverage and breakdowns to that route, separately from goalie exposure. |
| G7 Puck creation | Identify supported self-created or teammate-created opportunities. Do not invent future plays. |
| G8 Finishing ownership | Compare who can finish each route, who facilitates, and what competing or independent routes remain. |
| G9 Collective resolution | Consider all G0–G8 candidates together and identify three or four recipients with comparative reasoning. |
| G10 Core assembly | Assemble G9's exact decisions once, without re-ranking or filling vacant slots. |

Carry one cumulative, revisable conclusion per player through G0–G8. Treat missing evidence as unknown, not a negative finding or an automatic player veto. Do not add per-gate pass/fail filters, numeric weights, odds, star bias, a requirement to have scored an identical goal before, or mandatory teammate exclusivity. Actual credited finishing actions and actual goalie concessions are the evidence; attempts, saves, and shot-origin zones cannot establish net-entry exposure. Freeze before puck drop; use postgame facts only for grading and audit.

A pregame replacement must document the new pregame observation, affected gate conclusion, comparison to the outgoing skater's independent routes, and why the collective conclusion changed. Do not rewrite or backdate an issued card.

## Implementation boundary

`unrestricted_blender.py` is a diagnostic CLI. It preserves credit, mechanism, target and current deployment evidence separately. It never presents its role-based shortlist as an authoritative Core. A source-backed location where a puck beat the goalie is not inferred from rink shot-origin coordinates. No deliberate requirement for the skater to previously score on that same goalie or at that same net target was added. This CLI does not yet orchestrate the 11 gates, select the attack side, collect full live inputs, verify all eligible skaters, or persist a certified freeze.

User-supplied gate list and cumulative-reasoning design: [pinned Warmup Check](https://chatgpt.com/c/6b0e0e07-1be0-83ea-a971-baf57535ef93?messageId=0286189a-bf73-44cf-b941-c93e8fa44b27). The one-attack-side rule supersedes the earlier both-side carry-forward narrative.
