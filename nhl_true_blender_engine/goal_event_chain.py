"""Verified NHL GOAL-credit chain: finisher, credited assistants and goalie.

This is strictly historical source evidence. It never labels a future scorer,
infers an uncredited pass, or calls rink-origin coordinates an anatomical
goalie-mouth weakness. Used by the ORIGINAL G4/G5/G10/G10.5/G12/G15/G17
positions only; it is not a new master gate or numerical selection model.
"""
from __future__ import annotations
from datetime import date
from urllib.parse import urlsplit

NHL_PBP = "OFFICIAL_NHL_DATED_PBP_SHOT_MECHANISM"


def _id(value):
    if value is None or isinstance(value, bool):
        return None
    result = str(value).strip()
    return result if result.isdigit() and int(result) > 0 else None


def verified_goal_chain(event, slate_date=None):
    """Return only officially attributed NHL goal actors, with exact game ID.

    Missing assist IDs are unknown, never credited to the shooter, and do not
    prove that the goal was independently created without a setup.
    """
    if not isinstance(event, dict) or event.get("type") != "goal":
        return None
    gid = _id(event.get("gameId"))
    event_id = event.get("eventId")
    # A shooting participant or fallback playerId is NOT an official goal
    # scorer identity. Only the NHL's explicitly credited scorer qualifies.
    scorer = _id(event.get("scorerPlayerId"))
    url = event.get("sourceUrl")
    played = event.get("date")
    if not (gid and scorer and event_id is not None
            and isinstance(url, str)
            and isinstance(played, str)):
        return None
    path = urlsplit(url)
    if (path.scheme != "https" or path.netloc != "api-web.nhle.com"
            or path.path != f"/v1/gamecenter/{gid}/play-by-play"):
        return None
    try:
        game_date = date.fromisoformat(played)
        if slate_date is not None and game_date >= date.fromisoformat(slate_date):
            return None
    except ValueError:
        return None
    assists = [_id(event.get("assist1PlayerId") or event.get("assist1Id")),
               _id(event.get("assist2PlayerId") or event.get("assist2Id"))]
    credited = [a for a in assists if a is not None]
    if scorer in credited or len(credited) != len(set(credited)):
        return None
    zones = event.get("originZones") or []
    if not isinstance(zones, list):
        zones = []
    return {
        "gameId": gid, "eventId": str(event_id),
        "date": game_date.isoformat(), "scorerPlayerId": scorer,
        "creditedAssistPlayerIds": credited,
        "assist1PlayerId": assists[0], "assist2PlayerId": assists[1],
        "opponentGoalieId": _id(event.get("goalieId")),
        "shotType": event.get("shotType"),
        "originZones": [z for z in zones if isinstance(z, str) and z],
        "situationCode": event.get("situationCode"),
        "sourceUrl": url,
        "creditedScorerDistinctFromAssists": True,
        "missingAssistsDoNotEstablishNoSetup": True,
        "notProofOfTonightGoal": True,
    }


def source_recorded_goal_chains(player, slate_date):
    """Extract independent NHL PBP goal credits from one player's source.

    The mechanism receipt can include MoneyPuck shot observations, but those
    must never duplicate or replace an NHL credited goal or credited assist.
    """
    if not isinstance(player, dict) or player.get("id") is None:
        return []
    pid = _id(player["id"])
    wrapper = player.get("shotMechanism") or {}
    data = wrapper.get("data") or {}
    if (not pid or not isinstance(data, dict)
            or str(data.get("playerId")) != pid
            or data.get("slateDate") != slate_date):
        return []
    seen = set()
    out = []
    for event in data.get("events") or []:
        if not isinstance(event, dict) or event.get("sourceType") != NHL_PBP:
            continue
        chain = verified_goal_chain(event, slate_date)
        if not chain or chain["scorerPlayerId"] != pid:
            continue
        key = (chain["gameId"], chain["eventId"])
        if key not in seen:
            seen.add(key)
            out.append(chain)
    return sorted(out, key=lambda c: (c["date"], c["gameId"], c["eventId"]))


def same_lane_scorer_vs_feeder(candidate, rival, lane, slate_date):
    """Review observed actor identities for the original G10.5 comparison.

    This review cannot assert future certainty. A credited assist is a helper
    on THAT past event, not a new independently scored goal. If both players
    scored with the other assisting on different events, no historical
    source proves which one will finish next.
    """
    cid, rid = _id(candidate.get("id")), _id(rival.get("id"))
    if not cid or not rid or cid == rid or not isinstance(lane, str):
        return None
    a = [e for e in source_recorded_goal_chains(candidate, slate_date)
         if lane in e["originZones"] and rid in e["creditedAssistPlayerIds"]]
    b = [e for e in source_recorded_goal_chains(rival, slate_date)
         if lane in e["originZones"] and cid in e["creditedAssistPlayerIds"]]
    if not a and not b:
        return None
    urls = sorted({e["sourceUrl"] for e in a + b})
    return {
        "result": "CANDIDATE" if a and not b else
                  "RIVAL" if b and not a else "UNSEPARATED",
        "comparison": "OFFICIAL_SAME_GOAL_SCORER_VERSUS_CREDITED_ASSIST_ACTOR",
        "lane": lane, "candidatePlayerId": cid, "rivalPlayerId": rid,
        "candidateScoredRivalCreditedAssist": a,
        "rivalScoredCandidateCreditedAssist": b,
        "candidateOwnGoalEvents": len(a),
        "rivalOwnGoalEvents": len(b),
        "historicalGoalTotalsNeverRankRecipients": True,
        "creditedAssistsNeverCountAsOwnedGoals": True,
        "opponentGoalieMechanismReviewedSeparatelyAtG5": True,
        "notProofOfTonightGoal": True,
        "sourceUrls": urls,
    }

def same_lane_goalie_conceded_goal_mechanism(
        candidate, rival, lane, slate_date, goalie_id, goalie_context):
    """G10.5 directly compares credited FINISHING actions against this
    opponent's actual conceded-goal action, not total goals or shot volume.

    A historical absence is not a prediction. Where both actors have verified
    credited goals in the SAME lane and the goalie has independently sourced
    concessions there, select a supported action only if exactly one actor's
    scoring SHOT TYPE matches observed goalie goal-concession shot types.
    Ties, absent roles and incomplete source data stay explicitly unresolved.
    """
    if not isinstance(goalie_context, dict) or not _id(goalie_id):
        return None
    def origin(value):
        return str(value or "").upper().strip().replace(" ", "_")
    target=origin(lane)
    if not target:
        return None
    goal_events=[]
    for area, observations in (goalie_context.get("observedAreas") or {}).items():
        if origin(area)!=target or not isinstance(observations,dict):
            continue
        for event in observations.get("officialConcededGoalEvents") or []:
            if not isinstance(event,dict) or event.get(
                    "actualCreditedGoalConceded") is not True:
                continue
            if _id(event.get("goalieId"))!=_id(goalie_id):
                continue
            if not isinstance(event.get("date"),str) or (
                    event["date"]>=slate_date):
                continue
            gid=_id(event.get("gameId"))
            url=event.get("sourceUrl")
            if not gid or not isinstance(url,str):
                continue
            parsed=urlsplit(url)
            if not (parsed.scheme=="https" and
                    parsed.netloc=="api-web.nhle.com" and
                    parsed.path==f"/v1/gamecenter/{gid}/play-by-play"):
                continue
            if origin(event.get("shotOrigin"))!=target:
                continue
            if not isinstance(event.get("shotType"),str) or not event["shotType"].strip():
                continue
            goal_events.append(event)
    if not goal_events:
        return None
    own=[]
    for player in (candidate,rival):
        exact=[e for e in source_recorded_goal_chains(player,slate_date)
               if target in {origin(z) for z in e.get("originZones") or []}
               and isinstance(e.get("shotType"),str) and e["shotType"].strip()]
        if not exact:
            # Missing a dated scorer receipt is NOT evidence of a losing
            # mechanism and must not hand the other player a forced win.
            return None
        own.append(exact)
    conceded_types={e["shotType"].lower().strip() for e in goal_events}
    matched=[sorted({e["shotType"].lower().strip() for e in rows}
                    & conceded_types) for rows in own]
    if bool(matched[0])==bool(matched[1]):
        return None  # Both finish the goalie-supported action, or neither.
    return {
        "result":"CANDIDATE" if matched[0] else "RIVAL",
        "comparison":"OFFICIAL_CREDITED_GOAL_SHOT_ACTION_VS_GOALIE_CONCEDED_GOAL_ACTION",
        "candidatePlayerId":_id(candidate.get("id")),
        "rivalPlayerId":_id(rival.get("id")),
        "goalieId":_id(goalie_id),"lane":target,
        "candidateHistoricalScoringTypes":sorted(
            {e["shotType"].lower().strip() for e in own[0]}),
        "rivalHistoricalScoringTypes":sorted(
            {e["shotType"].lower().strip() for e in own[1]}),
        "goalieHistoricalConcededGoalTypes":sorted(conceded_types),
        "candidateMatchedCreditedGoalActions":matched[0],
        "rivalMatchedCreditedGoalActions":matched[1],
        "bothRolesOfficiallyCredited":True,
        "notAssistsOrShotVolume":True,
        "noGoalTotalsTiebreak":True,
        "notGoalMouthAnatomy":True,
        "notProofOfTonightGoal":True,
        "sourceUrls":sorted({e["sourceUrl"] for e in (
            own[0]+own[1]+goal_events)}),
    }
