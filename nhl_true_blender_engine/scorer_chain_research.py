"""Research-only pregame scorer-chain evidence reconciliation.

Does NOT issue a Core, alter gate dispositions, or use postgame labels.
Feeds observations to the existing G3-G5, G9, G10/G10.5, G12, G15-G17
owners only after original source provenance is verified. This module
must not be promoted into selection until paired historical 3/3 proof.
"""
from __future__ import annotations
from datetime import datetime, timezone


def _utc(value):
    if not isinstance(value, str):
        raise ValueError("Missing source timestamp")
    dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if dt.tzinfo is None or dt.utcoffset() is None:
        raise ValueError("Source timestamp must include timezone")
    return dt.astimezone(timezone.utc)


def _asof(events, cutoff):
    limit = _utc(cutoff)
    accepted = []
    rejected = []
    for event in events:
        try:
            when = _utc(event.get("observedAt"))
            played = _utc(event.get("eventAt"))
            valid = when <= limit and played < limit
        except (ValueError, TypeError):
            valid = False
        if valid and str(event.get("sourceUrl", "")).startswith("https://"):
            accepted.append(event)
        else:
            rejected.append(event.get("eventId"))
    return accepted, rejected


def reconcile_scorer_chains(player_id, teammate_ids, player_events,
                            goalie_concessions, cutoff):
    """Return source-backed goal *event* ownership, not a future prediction.

    Expected event fields: eventId, eventAt, observedAt, sourceUrl,
    scorerId, assistIds, shotType, originZone, gameState.
    Goalie concession events use the same action/zone/state fields.
    Zone means rink-origin zone, not an invented anatomical target.
    """
    own, rejected_player = _asof(player_events, cutoff)
    conceded, rejected_goalie = _asof(goalie_concessions, cutoff)
    player_id = str(player_id)
    teammates = {str(x) for x in teammate_ids}
    owned = []
    assisted = []
    for event in own:
        scorer = str(event.get("scorerId", ""))
        assists = {str(x) for x in (event.get("assistIds") or [])}
        if scorer == player_id:
            owned.append(event)
        elif player_id in assists:
            assisted.append(event)
    matches = []
    for event in owned:
        if not all(event.get(k) for k in ("shotType", "originZone", "gameState")):
            continue
        for goalie_event in conceded:
            if all(event.get(k) == goalie_event.get(k)
                   for k in ("shotType", "originZone", "gameState")):
                matches.append({
                    "ownedGoalEventId": event.get("eventId"),
                    "goalieConcededEventId": goalie_event.get("eventId"),
                    "shotType": event["shotType"],
                    "originZone": event["originZone"],
                    "gameState": event["gameState"],
                    "scorerId": player_id,
                    "assistIds": event.get("assistIds") or [],
                    "playerSourceUrl": event["sourceUrl"],
                    "goalieSourceUrl": goalie_event["sourceUrl"],
                })
    rival_owners = sorted({
        str(e.get("scorerId")) for e in own
        if str(e.get("scorerId")) in teammates
        and str(e.get("scorerId")) != player_id
    })
    return {
        "playerId": player_id,
        "ownedGoalEvents": len(owned),
        "assistedOtherPlayersGoalEvents": len(assisted),
        "historicalGoalEventMatches": matches,
        "historicalMatchedRoute": bool(matches),
        "meaningfulTeammateFinishersForG10_5": rival_owners,
        "rejectedPostCutoffOrUnverifiablePlayerEvents": rejected_player,
        "rejectedPostCutoffOrUnverifiableGoalieEvents": rejected_goalie,
        "futureScorerIdentityProven": False,
        "mayAuthorizeG18Core": False,
        "interpretation": (
            "A historical scorer-goalie event match is evidence of a "
            "physical scoring route, not proof of tonight's scorer."
        ),
    }

def observe_existing_gate_chain(player_id, scorer_goal_events, goalie_goal_events,
                                teammate_ids=()):
    """Use the *existing* G5 source receipts; never alter a gate verdict.

    The two collections already passed source validation in the original
    engine. This observation preserves event IDs and scorer/assister roles
    for G5, G10, G10.5, G12, G15 and G17 diagnostics.
    """
    player_id = str(player_id)
    teammates = {str(i) for i in teammate_ids}
    matches = []
    owned = []
    feeder = []
    for e in scorer_goal_events or []:
        if not isinstance(e, dict):
            continue
        # The official shooter_mechanism normalizer records the goal actor as\n        # playerId, not scorerId. This is a credited GOAL event, not a shot.\n        if e.get("type") != "goal":\n            continue\n        scorer = str(e.get("scorerId") or e.get("playerId") or "")
        assists = {str(i) for i in (e.get("assistIds") or [])}
        if scorer != player_id:
            if player_id in assists:
                feeder.append(e.get("eventId"))
            continue
        owned.append(e.get("eventId"))
        for g in goalie_goal_events or []:
            if not isinstance(g, dict):
                continue
            shot = str(e.get("shotType") or "").casefold().strip()
            conceded_shot = str(g.get("shotType") or "").casefold().strip()
            origins = {str(z).casefold().replace("_", " ").strip()
                       for z in (e.get("originZones") or [])}
            conceded_origin = str(g.get("shotOrigin") or "").casefold().replace("_", " ").strip()
            if shot and shot == conceded_shot and conceded_origin in origins:
                matches.append({
                    "ownedGoalEventId": e.get("eventId") or e.get("sourceRecordId"),
                    "goalieConcededEventId": g.get("eventId"),
                    "playerId": player_id,
                    "shotType": e.get("shotType"),
                    "shotOrigin": g.get("shotOrigin"),
                    "assistIds": sorted(assists),
                    "sourceUrls": [x for x in (e.get("sourceUrl"), g.get("sourceUrl")) if x],
                })
    return {
        "historicalOwnedGoalEventIds": owned,
        "historicalFeederOnlyEventIds": feeder,
        "physicalFinisherGoalieMatches": matches,
        "teammateIdsForExistingG10_5": sorted(teammates - {player_id}),
        "isObservationNotSelection": True,
        "futureGoalProven": False,
    }
