# Unrestricted: G0–G6 evidence review

The regular Unrestricted NHL ingestion command on this branch now uses these gates by default and then hands evidence to the unchanged G7–G10. The optional review flag stops at G6 and never issues a Core. Original, workflows, Pages, and saved decisions are outside this change.

1. **G0:** Compare the two named opposing goalies using sourced NHL EDGE saves/shots/goals by shot-origin zone and league percentile. Carry one attacking team and one weakness. This mode does not use raw total goals allowed as a fallback. Behind-net and neutral-zone data remain in the receipt but do not compete as direct shooting lanes. Ties in percentile use sample support, not team strength or scorer popularity.
2. **G1:** Check the full selected-side roster, projected availability and unique identities. Use official position codes (or official roster group when absent); recognize explicit scratch statuses. A supplemental dated projected roster can be supplied for a recalled skater absent from the general roster feed. Lack of a visible line label is not a cut.
3. **G2:** Preserve independent event-backed natural finishing-style annotations; do not relabel generic shot types as an archetype. Carry an archetype when its evidence fits the selected lane. Unsourced player archetypes remain pending rather than being supplied from reputation or season totals.
4. **G3:** Match position group and shooting hand using attributed goal events in that lane. Show all four buckets and boundary events, and compare the event coverage against EDGE's aggregate. A supported non-leading bucket remains eligible.
5. **G4:** Keep origin, finishing action and goalie net entry independent. Preserve conditional/edge goalie examples and disputed shooter examples separately. A direct net-entry claim needs actual target evidence; an unresolved action-lane fit stays flagged, not certified or replaced with a guessed target.
6. **G5:** Verify the current RotoWire unit and match it to scored action and lane under comparable strength. A sourced player/goal join and current assignment are required. The G4 net-entry comparison remains separate from proof that tonight's unit provides access.
7. **G6:** Count credited defense concessions by lane, action, shooting hand and position. Separate EV/PP and edge examples. An event may count as a defense concession without proving the goalie was beaten cleanly. Retain coverage of completed shutouts; no setup/pass/sequence-start requirement.

## Reproduce safely

Run the NHL input collector against a dated official source snapshot and independently annotated goal IDs:

    python unrestricted/run_from_nhl.py YYYY-MM-DD --mode projected \
      --source-snapshot snapshot.json --evidence reviewed-annotations.json \
      --review-g0-g6 --output gate-trace.json

Use source-backed historical goal annotations (shooterArchetype, shotOriginZone,
finishingAction, goalieTarget, zoneBoundary, conditionalGoalieState) only where
known. The annotation must resolve to a credited NHL game/event, scorer, goalie
and date, and have a source URL and observation timestamp. The normal collector extracts explicitly documented scoring lanes, finishing behaviors and actions from official NHL recaps when independently matched to a credited goal. Generic play-by-play does not provide all those details; unknowns and conflicting observations are visible, not promoted from coordinates or a box-score shot label. A saved ledger with these annotations
and observed EDGE receipts can be replayed using:

    python unrestricted/run_g0_g10.py ledger.json roster.json YYYY-MM-DD

Set g0_g6_alignment to walkthrough_v1 and stop_after_g6 to true in that ledger.

The Dec. 9 DET–NJD review used New Jersey's full projected 18-player census,
NHL EDGE for Tarasov and Hellebuyck, 29 official Detroit game feeds (81 credited
non-empty-net goals), and independent goal annotations. No scorer is hard coded
in the review path. The Buffalo Gritsyuk example remains a conflict to examine:
the club's high-slot description and the credited event's near-net coordinate
cannot be silently merged into one clean witness.
