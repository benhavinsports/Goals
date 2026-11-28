# Unrestricted Blender V3 — frozen three-gate architecture
Status: paper-testing implementation; not live-certified.

G0 — Scoring environment: evaluate complete matchup interaction on both sides, including offense, defense, goalie, current personnel and deployment. No premature goalie-side exclusion.
G1 — Individual identification: compare every eligible player within each matchup, including competing creation and finishing roles and self-created opportunities. Return the individual matchup survivor with comparative reasoning.
G2 — Core selection: compare all available matchup survivors collectively and select the final unrestricted Core, with inclusion and exclusion reasoning. G2 is essential.

Research, eligibility collection, confirmation, freeze and grading are outside the gates. No historical goal-count rankings, odds, star or reverse-star bias, invented weights, legacy labels, additional selection gates, or predetermined players. History is supporting context, not mandatory mechanism matching. Missing evidence in one matchup is disclosed; proceed with the other available matchups. Do not fabricate evidence. No architecture change without user authorization; audit execution first. Keep original and repeated runs separately. Use pre-puck evidence and grade only after freezing. No live wagering certification.

Historical record (reported manual diagnostics, not independently reproduced):
| Date | Original ticket | Original hits | First reconstruction | Hits | Execution retest |
|---|---|---:|---|---:|---|
| Nov 22 | Cuylle/Rantanen/Kantserov | 1 | Jarvis/Johnston/Kantserov | 1 | Blake/Quinn/Kantserov, reported 3 |
| Nov 23 | Caufield/Gauthier/Boldy | 1 | Newhook/Gauthier/Kaprizov | 3 | preserved |
| Nov 24 | Eichel/Podkolzin/Draisaitl | 2 | Eichel/Podkolzin/McDavid | 3 | preserved; single-game diagnostic only |
| Nov 25 A | Geekie/Thompson/Coronato | 1 | Norris/Farabee/Geekie | 3 | preserved |
| Nov 25 B | Johnston/Boldy/Eriksson Ek | 1 | Boldy/Eriksson Ek/Johnston | 1 | Coleman/Norris/Leonard, reported 3 |
| Nov 27 | Vilardi/Podkolzin/Doan | 1 | Vilardi/Draisaitl/Kulich | 3 | preserved |

Original 7/18, 0/6; first reconstruction 14/18, 4/6; after Nov 22 retest composite 16/18, 5/6; after Nov 25 retest composite 18/18, 6/6. Composite uses repeated hindsight-exposed manual selections, not a fresh independent test. Individual comparisons were not exhaustive and G2 was subjective. Nov 25 NJD-CBJ evidence was missing; other 13 matchups proceeded. No verified predictive superiority. Do not hardcode historical selections into runtime.

Implementation: v3.py orchestrates a supplied qualitative reasoner through precisely three stages. It records coverage, uncertainty, comparative decisions and final Core. The reasoner and evidence collection are not provided by the orchestration layer; no automated live engine or dashboard switch is claimed. Small-slate policy not newly established; caller explicitly specifies requested Core size, with same-game diagnostic outside this runner.