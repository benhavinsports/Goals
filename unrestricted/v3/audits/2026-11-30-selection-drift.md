# November 30, 2026 — Unrestricted V3 selection-drift audit

## Scope and preservation

This is a forensic audit of the November 30 projected-card revisions. It does not select players, grade outcomes, or change the frozen three-gate methodology. The existing card, run records, V3 specification, engine files, and dashboard data are left untouched.

## Governing methodology

The frozen V3 specification defines exactly three selection gates:

- **G0 — Scoring environment:** evaluate the complete matchup interaction on both sides, including offense, defense, goalie, current personnel and deployment. Do not prematurely exclude either goalie-attack direction.
- **G1 — Individual identification:** compare every eligible player within each matchup, including competing creation and finishing roles and self-created opportunities. Return the individual matchup survivor with comparative reasoning.
- **G2 — Core selection:** compare all available matchup survivors collectively and select the final unrestricted Core, with inclusion and exclusion reasoning.

Research, eligibility collection, confirmation, freeze and grading are outside the gates. Do not add gates, import the legacy G0–G18 process, or use odds, star bias, historical goal-count rankings, or invented weights.

## Saved-record timeline

### 03:45 ET — early partial card

The saved card contained Gabriel Vilardi, Cole Caufield and Auston Matthews. Its status was `manual_projected_partial_individual_comparison`. The accompanying limitations explicitly said all six games were screened but the individual comparison was not exhaustive; depth skaters, exact defensive coverage and goalie-concession mechanisms were not verified.

### 12:27 ET — projected Core revision

The saved Core changed to Gabriel Vilardi, Cole Caufield and Matthew Knies. The six matchup survivors listed in the same artifact were Shane Pinto, Jackson Blake, Matthew Knies, Auston Matthews, Gabriel Vilardi and Cole Caufield. G2 excluded Matthews, Pinto and Blake.

### 13:13 ET — partial-status correction

The same 12:27 Core was retained, but the card status was changed to `projected_core_partial`. The limitation explicitly acknowledged that G1 was not exhaustive at the full eligible-player and goal-zone comparison level.

### 13:31 ET — replacement card

The Core was overwritten with Auston Matthews, Gabriel Vilardi and Logan Cooley. The new G1 record named no survivor in CAR@NYR and CBJ@PIT, and named Matthews, Vilardi and Cooley in PHI@TOR, CHI@WPG and MTL@UTA. It listed player names for five matchups, but did not preserve a complete candidate-by-candidate evidence matrix. G2's rationale largely restated each selected player's local role and recent goal production; it did not show a transparent collective comparison across every available matchup survivor.

## Corrected findings

### Finding 1 — the prior audit mis-stated G0

The previous conversational audit described G0 as selecting one attack side and permanently restricting G1 to that side. **That is not the frozen V3 rule.** It imports a different earlier architecture and must not be used here.

Under V3, G0 must assess both opposing-goalie attack directions. Neither side is prematurely removed. G1 compares eligible players on both sides of the matchup and resolves the individual matchup survivor. Therefore, the Cooley-versus-Caufield change cannot be declared invalid merely because they attack opposite goalies. The question is whether the two-sided G0 evidence and complete G1 comparison actually support the new survivor.

### Finding 2 — G0 evidence was not consistently comparable

The 12:27 MTL@UTA entry emphasized Utah's goals-against rate and Vejmelka's projected save percentage, then assessed Caufield's Montreal-side route. The 13:31 entry compared Fowler's recent nine-game save percentage with Vejmelka's November/season figures and used Montreal's recent team scoring slump to favor Utah's attack.

That is not a clean, like-for-like two-direction comparison. The record does not show comparable goalie windows, the same vulnerability dimensions for both goalies, and the corresponding offensive/defensive route evidence side by side. Team scoring form is context, not a substitute for the goalie-specific and player-specific comparison.

The same problem appears in other games: goalie identity and status changed between reports, and some branches remained unresolved. A later G0 finding must retain those branches and counterevidence rather than silently treating a projection as confirmed.

### Finding 3 — G1 was not demonstrated exhaustively

The 12:27 artifact expressly disclosed that the full individual comparison was incomplete. The 13:31 artifact added lists of 24 player names in five matchups and summarized line combinations, but a name list is not proof that every eligible candidate was individually compared.

For each candidate, the record needs the candidate's own finishing mechanism, current route, creator/receiver/finisher responsibility, deployment evidence, goalie-specific concession alignment, opposing defensive interaction, and meaningful same-matchup challengers. Missing evidence must be labeled missing; it cannot be replaced by a line-role label or a season-goal total.

Specific cases:

- **Vilardi:** the top-line interior receiving route is a coherent hypothesis, but the record does not fully establish why his own finishing action defeats Connor, Scheifele and other Winnipeg alternatives against the actual Chicago goalie branch.
- **Caufield:** the release role with Larkin/Slafkovsky and PP1 access was recorded at 12:27. The later exclusion does not supply a complete player-level comparison showing why Cooley's finishing action is superior to Caufield's against the two goalies.
- **Knies:** NHL.com's November 30 projected lineup places him with Del Bel Belluz and Johnson on line two. That fact alone does not disqualify him. The claimed PP1 assignment needs its own dated source, and the comparison against Fantilli, Voronkov, Nichushkin and other Columbus finishers was not fully evidenced.
- **Matthews:** NHL.com's projected lineup places him with Paul and Roslovic on Toronto's top line. That supports deployment, not automatic finishing ownership. The 13:31 record does not establish why his direct-release route beats Tavares, Nylander and Marchenko.
- **Cooley:** the later record cites his recent multi-goal game and team-leading goal total, plus a second-line/PP1 role. Those facts do not alone establish his exact finishing mechanism or prove that he beats Caufield, Guenther, Keller and the other Utah candidates.

### Finding 4 — G2 was not a demonstrated collective resolution

G2 must compare all matchup survivors against one another. The 13:31 record did not show a cross-matchup comparison matrix, common comparison dimensions, or explicit reasons why the selected routes outranked the other available matchup survivors. It effectively carried forward three local G1 labels and presented them as a Core.

The record therefore does not establish that the new Core was superior to the prior Core. Nor does the earlier 12:27 Core become fully certified simply because it was saved first: its own G1 incompleteness was explicitly disclosed.

## Required repair — preserve the three gates

No new gate is required. Keep G0, G1 and G2 unchanged, but make each gate hand off evidence rather than a bare label.

### G0 handoff: two-sided scoring-environment record

For each matchup, retain both attack directions independently. For each goalie branch, record identity and status, observation time, comparable recent and season evidence, specific conceded scoring locations/actions, counterevidence, opponent defensive coverage, current offensive personnel and deployment. G0 does not select a player and does not silently eliminate one direction.

### G1 handoff: complete matchup candidate comparison

Build the eligible pool for both teams. Give each eligible candidate an individual record tied to the G0 branches. Compare the player's own finishing action and scoring route against the relevant goalie concession and defensive interaction. Identify setup versus finishing ownership, self-created routes, deployment and meaningful challengers. Return one matchup survivor only when the comparative evidence supports one; otherwise record the unresolved matchup and exactly what comparison is missing.

### G2 handoff: explicit slate-wide survivor comparison

Compare every G1 survivor in one collective table using the same qualitative dimensions: route-to-goal specificity, actual finishing ownership, goalie-specific alignment, deployment certainty, defensive interaction, challenger separation and counterevidence. For every selected player, state why that route beats the other matchup survivors. For every excluded survivor, state the decisive reason. Do not change names merely because a new narrative can be written around them.

## Freeze and change control

- Preserve the 03:45, 12:27, 13:13 and 13:31 artifacts as historical versions.
- Do not rewrite the November 30 card as if a later selection had been the original.
- Do not modify the frozen V3 specification or runtime as part of this audit.
- Any future pregame change must identify the new evidence, the exact G0/G1/G2 conclusion it changes, the prior selection affected, and the timestamp before puck drop.
- Once a selected game's puck drops, freeze that leg. No retroactive replacement.
- Do not describe a card as complete, confirmed, or certified when the full G0→G1→G2 evidence chain is absent.

## Audit disposition

**November 30's 12:27 Core and 13:31 replacement Core are both uncertified.** The 12:27 record openly acknowledges incomplete G1 evidence. The 13:31 replacement does not demonstrate exhaustive G1 comparison or collective G2 separation. The prior conversational claim that V3 requires one attack-side lock at G0 is corrected as inconsistent with the frozen V3 specification.

No player selection is issued by this audit.
