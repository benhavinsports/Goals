# Unrestricted Blender G0-G10 production contract

This is the live Unrestricted engine, separate from Original G0-G18 and the archived November 24 experiment. Preserve issued cards and grade them as issued.

## Gate order and exclusive responsibility

| Gate | Responsibility | Decision |
|---|---|---|
| G0 Target selection | Compare the two opposing goalies. Use NHL EDGE actual credited goals-against by rink area and official goalie-concession events. G0 is goalie-only; team defense belongs to G6. | Select exactly one goalie to attack and one attacking side. Never carry both sides. |
| G1 Eligible population | Census every available skater on the G0-selected attacking side using official NHL roster identity joined to RotoWire lineup inputs. | Only the complete selected-side pool enters G2. |
| G2 Shooter archetype | Establish each skater's own archetype from NHL EDGE credited skater goals by rink area. Use `goals` only. | A source-complete zero-goal profile is eliminated. Missing/invalid profiles are pending, not negative. |
| G3 Handedness | Compare the candidate's independently sourced shooting hand with handedness on credited goals conceded by the G0 target goalie. | A documented mismatch against a complete concession-hand sample is eliminated. Incomplete evidence is pending. Never self-compare. |
| G4 Finishing mechanism | Match the player's actual credited-goal areas to the target goalie's actual credited-goals-against areas. This is scorer capability versus opponent vulnerability, not head-to-head history. | A shared credited-goal area passes. Complete non-overlapping profiles are eliminated. Missing profiles are pending. |
| G5 Deployment | Verify current EV/PP access from dated RotoWire unit assignments. A unit is access, not finishing ownership. | A sourced current unit passes. A complete RotoWire census with no unit is eliminated. Missing deployment source is pending. |
| G6 Defensive interaction | Match the candidate's documented scoring origin to an actual credited-goal defensive breakdown conceded by tonight's opponent. Separate from G0 goalie selection. | A matching sourced breakdown passes. Missing/incomplete breakdown evidence is pending. |
| G7 Puck creation | Trace the exact credited setup-to-finisher chain and today's projected unit. A current setup teammate's credited assist is direct evidence; a documented self-created/rebound route is also valid. | A supported current creation route passes. Missing evidence is pending. |
| G8 Finishing ownership | Distinguish the credited goal scorer from setup/assist-only players. Use recent credited goals to confirm current finishing ownership. | A recent credited finisher with a current projected route passes. Explicit setup-only status is eliminated; missing recent confirmation is pending. |
| G9 Collective resolution | Compare only G0-G8 passers across the slate. Preserve incomparable alternatives; multiple players from one game are allowed. | Select three or four only when evidence resolves the cutoff. No recency, volume, odds, star, or arbitrary tie-break. |
| G10 Core assembly | Assemble G9's exact identities once. | No reranking, substitution, or filling vacant slots. |

## Sequential execution rules

- Every gate is a real sequential eliminator. Only G0/G1 survivors enter G2; only G2 PASS records enter G3; and so on through G8. A downstream gate must never record a player who did not pass the preceding gate.
- Each gate records entered, passed, eliminated, and pending counts, plus the evidence and reason for each decision.
- **PASS** advances. **ELIMINATED** removes only a documented mismatch. **PENDING** is neither pass nor elimination: the player stays in the research queue and does not advance until the missing source is resolved.
- Missing evidence is never converted into a negative. Do not require a skater to have scored against tonight's exact goalie or to have reproduced the exact target area. Match scoring capability to the target goalie's independently observed vulnerability.
- The live adapter collects NHL EDGE goalie profiles first, executes G0/G1 to identify the selected-side pool, then collects NHL EDGE skater profiles only for those skaters. The final persisted result is one sequential G0-G10 execution.
- NHL EDGE `goals` and `goalsAgainst` are credited-goal counts by rink shot-origin area. Do not use SOG, shots against, saves, save percentage, percentiles, or shot-attempt volume as selection evidence. These areas are not goal-mouth impact coordinates; never relabel them glove, blocker, or five-hole placement.
- G2/G4 use current-season credited-goal area profiles. G3/G6/G7 use independently receipted official credited-goal events and annotations. G5 uses RotoWire deployment receipts. G8 uses a 14-day credited-goal confirmation window.
- G0 compares goalies only. Team defensive interaction is reserved for G6 and must not be folded into G0.
- G9 is slate-wide, has no one-player-per-game quota, and has a maximum Core size of four. A different action or area does not prevent comparison; incomparable evidence is not resolved by date or volume shortcuts.

## Snapshot and source requirements

The timestamped snapshot includes the slate/game census, official projected or confirmed roster identities, both goalie identities, handedness receipts, official credited-goal events, current RotoWire units, NHL EDGE goalie/skater credited-goal-area profiles, and setup/defensive annotations where available. Projected and confirmed inputs remain separate.

NHL EDGE maps are keyed by stable NHL player ID:
- `edge_goalie_profiles[id]`: source, observation time, and `goals_against` by area.
- `edge_skater_profiles[id]`: source, observation time, and `goals` by area.

Every source value needs a URL and timestamp no later than run `as_of`. Missing profiles remain pending, never fabricated zeros.

Production command:

```bash
python -m unrestricted.run_from_nhl YYYY-MM-DD --mode projected --lookback 60
```

The output contains the sequential gate trace, per-gate progression, pending research, G9 decisions, and exact G10 assembly. Certification requires no unresolved G0-G8 pending records, a resolved three- or four-player G9 Core, and complete scheduled-slate and selected-side censuses.
