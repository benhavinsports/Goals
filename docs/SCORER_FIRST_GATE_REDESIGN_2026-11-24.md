# NHL TRUE BLENDER — scorer-first G0–G18 redesign (single shared event chain)

**Source authority:** original September 29 onward `NHL_Blender_Automated_Run_State.json` and restored `docs/MASTER_SPEC.md`. **Research candidate. Do not merge until verified 3/3 holdout.** This is a redesign of how the original gates share and adjudicate evidence, not the addition of a gate, a new scoring rank, or a different Core issuer.

## The one physical scoring situation

A scorer route is ONE source-bounded object identified by:
- Official game and original G0-selected opposing goalie **branch** (uncertain starter branches remain separate);
- Official player ID, credited goal scorer ID, and first/second credited **assist** IDs, never promoted to the scorer;
- The player's physical historical **goal-finishing** shot action and rink-origin lane;
- Strength state where literally observed, with UNKNOWN != EV/PP/PK;
- Shooter hand where sourced, versus the goalie **actual historically conceded GOALS**, shot type, approximate rink-origin and handedness where sourced;
- Separate G9 opponent **defensive GOAL-concession** route and direct teammate competing finishing opportunities;
- Dated source URL, official historical game ID and goal event ID, event dates strictly before each replay slate, and source-as-of status. All past source matches are evidence of a historical physical route, not a guaranteed tonight goal.

Historical scorer-goal events and goalie-conceded-goal events are stored as two separate source event arrays grouped by (game, goalie, player, zone, shot type, observed strength). **No scorer-goal × goalie-goal cartesian explosion**. A SHA-256 of all underlying event IDs is carried consistently through G4–G17 and the full source chain is stored once at G5 to respect the original ~100 MB persistence requirement.

## Keep EVERY original master gate, unchanged names and overlay

| Existing gate | One-chain responsibility |
|---|---|
| G0 | Survey all NHL games and both goalie attack directions; preserve each independently verified potential starter branch |
| G1 | Dated venue/rest/travel context; never a player rank |
| G2 | Complete eligible source roster (depth, defense, 11F/7D, PP2, PK, returns) |
| G3 | Actual goalie vulnerable origin + independent sample/counterevidence, not invented glove/blocker/five-hole |
| G4 | Own scorer's documented physical GOAL finishing action, multiple lanes retained, shots not goals |
| G5 | Connect OWN historical credited goal action to opponent goalie's independently conceded GOAL action, exact shot type/zone/hand where source supports it |
| G6 | Determine genuine strength-state and deployment access independently, no PP1 bias |
| G7 | Actual dated recurrence from the player's appearances, not mere last-five team games |
| G8 | Authentic goal-market context only, no odds shortcut |
| G9 | Defending team goal-conceding situation separately from opponent goalie |
| G10 | True scorer/goal-owner identity versus first/second assist/creator |
| G10.5 | One symmetric, complete same-physical-situation teammate comparison. No historical goal-total/shots tiebreak, no reciprocal A-defeats-B and B-defeats-A from alternate zones. Different physical situations are NOT direct recipient conflicts. Historical assisted/scored roles do NOT prove future recipient. Unresolved stays unresolved |
| G11 | Dated continuation of own physical action, separating attempts from OWN scored goals |
| G12 | Independent official credited goal check; assistants are not scorer credits |
| G13 | Original qualitative numerology/milestones, nonblocking, no invented formula |
| G14 | WHO route only with sourced physical anomaly, never quota |
| G15 | Own historical independent finish versus documented setup dependence, same source-scored event |
| G16 | Cross-game competition only among independently qualified complete routes; no forced exactly-three tie resolution |
| G17 | Contradictions across actual goalie branches, teammate direct route and current deployment; same event-chain source hash |
| G18 | Original one Core 3 from 3 separate games, labels evidence-derived. Freeze and save before publication |

Keep original overlay Steps 0–14 and 10.5 in their existing owner gates. The original 17 scoring-alignment situations remain under their existing authority: **do not replace them with fabricated new numbered situations**.

## Why this is a coordinated redesign instead of a patch loop

Previously G4 used a player shot archetype, G5 passed with a broad shooter/goalie weak-zone overlap (even with a zero event-level goal-action match), G10 described goal ownership, G10.5 compared historical goal totals or recent shot rates, and G15 repeated credited season goal checks. Those were each answering *different* questions. The new source graph makes all decisions refer to the SAME athlete's scored-goal action and opposing goalie branch, with dated source provenance and exact finish-vs-assist roles.

## Genuine historical same-input replay — November 19, 2026

Instead of recovering another source, the engine was fed the ORIGINAL master state's own immutable phase2 receipts: **12 official NHL games, 24 full G0 attack directions, 18,152 saved source receipts and 12,664 full gate rows** in each local replay, with as-of historical source timestamps. Baseline and redesigned engine both used the same rebuilt snapshot, and no postgame 11/19 scorer outcome was supplied to the selector.

| Original gate disposition | Rehydrated old engine | One-chain redesign |
|---|---:|---:|
| G0 PASS | 225 | 225 |
| G5 PASS | 210 | 0 |
| G10 PASS | 447 | 447 |
| G10.5 PASS | 366 | 0 |
| G17 PASS | 89 | 70 |
| G18 Core | None | None |
| Grade | NO CORE, NOT WIN | **NO CORE, NOT WIN** |

The archived phase2 source receipts have `PLAYER_GOAL_EVENTS` identities and URLs but no `PLAYER_SHOT_MECHANISM` receipts and no individually enumerated conceded-goal event arrays for its saved 2026-11-19 goalie-peer contexts. The original source permits broad G5 origin evidence, **not** a source-proven individual scorer-goal ↔ goalie-conceded-goal action join. The one-chain redesign correctly refuses to manufacture that missing event-link from historical aggregate totals. This does **not** mean the entire September onward archive is missing; it means the *selected historical phase2 source format* is insufficient to certify this stricter event-level redesign without additional existing source evidence.

Separately, the historical September 29–November 3 report has 46,080 evidence slots but **no verified independent G0–G18 Core execution** for its eight slates; slots are not full selection runs. No 3/3 historical win has been demonstrated for this redesigned model.

## Acceptance and deployment

The combined research code is in `nhl_true_blender_engine/scorer_situation_chain.py`, integrated into the original `engine.py` at G4/G5/G10/G10.5/G12/G15/G16; compact same-source fingerprints are carried through G4–G17. The gate order and no-quota rules are unchanged. A real 3/3 winner cannot be established from a blank Core or a historical hindsight choice.

**Current decision: DO NOT MERGE THE SELECTION RULES.** Independent as-of, pre-cutoff holdout 3/3 Core verification remains mandatory. Research result 0 G18 is not success, and unit tests do not prove goal prediction.
