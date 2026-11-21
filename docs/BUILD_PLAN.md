# Build plan and acceptance criteria

## Phase 1 — recover original logic
1. Preserve the master specification and source provenance.
2. Recover the exact original 17 scoring-alignment situations and original pairing/decision logic verbatim from the user's original materials. Do not synthesize replacements.
3. Inventory existing source files and historical replay artifacts as reference material; do not transplant known defects or undocumented behavior.
4. Create a traceability map: each gate, overlay step, situation and decision rule → implementation module → evidence fields → regression case.

## Phase 2 — engine architecture
1. Typed canonical entities: slate, game, team, goalie branch, eligible skater, evidence receipt, gate result, situation result, candidate pairing, Core card and audit event.
2. Separate source adapters from decision logic. Every observation retains source URL, source identity, observed/retrieved timestamps, stable subject IDs, raw/normalized provenance.
3. Normalize players, teams and goalies by stable IDs. Names are display labels, not identity keys.
4. Collect the complete player pool and both goalie attack directions before selection.
5. Execute every gate in exact sequence with candidate-level records. G10.5 between G10/G11; G16 before G17; G18 final.
6. Implement original overlay and 17 situations as original decision logic—not a generic weighted score or ranking.
7. Keep projected and confirmed evidence branches independent.
8. Continue source recovery until puck-drop freeze, with retries, backoff, deduplication and checkpoints, but no arbitrary per-cycle refresh cap.
9. Persist compact canonical artifacts and audit history. Keep large raw evidence outside Git.
10. Publish only a persisted canonical card; grade and audit after games conclude.

## Phase 3 — acceptance tests
- Unit tests for each gate's original purpose and each original situation.
- Sequence tests prove no gate/overlay step is skipped, combined or reordered.
- Full-pool matrix proves every eligible skater receives every required gate and overlay evaluation.
- Identity tests prove capitalization, punctuation and display-name variants cannot split one stable player ID.
- Goalie-branch tests prove both attack directions and projected/confirmed branches are independent.
- Pairing tests distinguish creator/feeder from independent finisher.
- G10.5 directly compares every meaningful same-lane challenger.
- Ordering tests prove G16 → G17 → G18.
- Recovery tests prove search continues until puck-drop freeze, without arbitrary cycle refresh limits.
- Persistence/publication tests prove no published status without canonical card ID, JSON and verified site artifact.
- Historical replay uses pinned saved evidence and no hindsight leakage.
- End-to-end live cycle: projected → confirmed → saved Core → publication → postgame grade.

## Acceptance rule
Green unit tests alone do not establish a working Blender. Acceptance requires an actual full-slate run executing the complete original decision process, persisting one canonical Core, publishing that exact artifact, and completing postgame grading. No invented picks or placeholder Core cards.
