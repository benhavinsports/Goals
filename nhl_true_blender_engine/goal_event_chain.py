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
