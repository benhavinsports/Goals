# Unrestricted G0–G3: Ledger-first cutover

The retired live decisions must not be restored: a standalone live EDGE table must not choose the G0 target; a prior goal in the selected lane must not decide a skater's G2 eligibility; a hand-only match must not pass G3. The Master Ledger supplies the goalie weakness and documented shooter archetypes. G1 remains the complete eligible lineup for the chosen side, using official player IDs and current dated lineups. G3 uses the handedness and forward/defense buckets without promoting the largest group into a veto.

This candidate does not change G4–G10 comparison logic or overwrite a saved card. Historical runner copies and evidence are for audits only. They are not fallback entry points for live selection.

## Do not deploy until verified

The Dec. 12 inputs archived by GitHub Actions run 48987875845 were checked without starting or publishing a new live slate. The first test with the unmodified Master Ledger selected a G0 target in only 4 of 13 games. A second isolated test joined the previously archived goalie-zone receipts into a copy of that Ledger. It recovered 12 of 13 targets, but only six selected targets produced a documented concession-to-archetype handoff. Neither test establishes full-slate conformance.

The cutover tests cover no live-source override, identity/date checks, and a true G0–G3 run in which a matching stored tag advances without a prior exact-lane goal. Existing sequential fixtures that use retired semantics still need to be migrated before production release. Reconcile the remaining handoffs against the saved Ledger evidence, run the live entry point against a complete pregame snapshot, and verify that the resulting card is not a partial artifact before merging or publishing.
