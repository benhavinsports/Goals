# Unrestricted G0–G3: Ledger-first cutover

The retired live decisions must not be restored: a standalone live EDGE table must not choose the G0 target; a prior goal in the selected lane must not decide a skater's G2 eligibility; a hand-only match must not pass G3. The Master Ledger supplies the goalie weakness and documented shooter archetypes. G1 remains the complete eligible lineup for the chosen side, using official player IDs and current dated lineups. G3 uses the handedness and forward/defense buckets without promoting the largest group into a veto.

The old runnable G0–G10 code and separate diagnostic selector have been removed. The only remaining Unrestricted selector is `run_g0_g10.py`, called by `run_from_nhl.py`. Original Blender, frozen selections, grades, and audits are not edited by this cutover.

G9 cannot use aggregate scorer and goalie zone totals to stand in for the two credited goals. Each alignment records the actual scorer and concession events with the same finishing action, net-entry target, and goal-origin zone under one shared source taxonomy. G10 assembles only G9's explicit result. No manual fill if the program does not select a Core.

The cutoff uses stored Master Ledger and dated scouting-ledger profiles. Live EDGE collection cannot substitute for the G0 target, and no G2 exact-lane goal or G3 hand-only shortcut remains. Evidence from the public scouting ledger is checked against the snapshot time and joined to stable official goal/player identities.

The Dec. 12 receipt was tested in isolation, excluding the two already-started games. The code is covered by regression tests, including aggregate-zone overlap with the wrong target or finishing action, and documented same-route events. Evidence coverage and results of any new live run are separate from code validation.
