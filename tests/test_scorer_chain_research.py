"""Source-fidelity tests for the isolated scorer-chain research helper."""
from nhl_true_blender_engine.scorer_chain_research import reconcile_scorer_chains

CUTOFF = "2026-11-19T15:00:00+00:00"
BASE = {"eventAt": "2026-11-18T21:00:00+00:00",
        "observedAt": "2026-11-19T12:00:00+00:00",
        "sourceUrl": "https://api-web.nhle.com/example",
        "shotType": "tip-in", "originZone": "slot", "gameState": "PP"}


def test_goal_owner_not_assist_owner():
    events = [
        {**BASE, "eventId": "own", "scorerId": "11", "assistIds": ["22"]},
        {**BASE, "eventId": "assist", "scorerId": "22", "assistIds": ["11"]},
    ]
    goalie = [{**BASE, "eventId": "conceded"}]
    got = reconcile_scorer_chains("11", ["22"], events, goalie, CUTOFF)
    assert got["ownedGoalEvents"] == 1
    assert got["assistedOtherPlayersGoalEvents"] == 1
    assert len(got["historicalGoalEventMatches"]) == 1
    assert got["meaningfulTeammateFinishersForG10_5"] == ["22"]
    assert got["futureScorerIdentityProven"] is False
    assert got["mayAuthorizeG18Core"] is False


def test_postcutoff_and_nonmatching_goalie_events_do_not_match():
    late = {**BASE, "eventId": "late", "scorerId": "11",
            "observedAt": "2026-11-20T12:00:00+00:00"}
    earlier = {**BASE, "eventId": "earlier", "scorerId": "11"}
    other_zone = {**BASE, "eventId": "other-zone", "originZone": "circle"}
    got = reconcile_scorer_chains(
        "11", [], [late, earlier], [other_zone], CUTOFF)
    assert got["ownedGoalEvents"] == 1
    assert not got["historicalMatchedRoute"]
    assert got["rejectedPostCutoffOrUnverifiablePlayerEvents"] == ["late"]


def test_existing_gate_observation_never_claims_unattributed_goal():
    from nhl_true_blender_engine.scorer_chain_research import observe_existing_gate_chain
    own = [{**BASE, "eventId": "missing-owner", "type": "goal", "originZones": ["slot"]},
           {**BASE, "eventId": "other-scorer", "type": "goal", "scorerId": "22",
            "assistIds": ["11"], "originZones": ["slot"]},
           {**BASE, "eventId": "owned", "type": "goal", "scorerId": "11",
            "assistIds": ["22"], "originZones": ["slot"]}]
    goalie = [{**BASE, "eventId": "goalie", "shotOrigin": "slot"}]
    result = observe_existing_gate_chain("11", own, goalie, ["22"])
    assert result["historicalOwnedGoalEventIds"] == ["owned"]
    assert result["historicalFeederOnlyEventIds"] == ["other-scorer"]
    assert len(result["physicalFinisherGoalieMatches"]) == 1
    assert result["futureGoalProven"] is False


def test_official_normalized_player_id_is_credited_goal_owner():
    from nhl_true_blender_engine.scorer_chain_research import observe_existing_gate_chain
    goal = {**BASE, "type": "goal", "playerId": "11",
            "eventId": "official-goal", "originZones": ["slot"]}
    shot = {**BASE, "type": "shot-on-goal", "playerId": "11",
            "eventId": "shot-only", "originZones": ["slot"]}
    conceded = {**BASE, "eventId": "goalie-concession", "shotOrigin": "slot"}
    result = observe_existing_gate_chain("11", [goal, shot], [conceded])
    assert result["historicalOwnedGoalEventIds"] == ["official-goal"]
    assert len(result["physicalFinisherGoalieMatches"]) == 1
