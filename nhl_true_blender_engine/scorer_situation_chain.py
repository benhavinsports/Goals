"""Original NHL Blender G0–G18: one sourced finishing-situation chain.

This module is an integrated scorer-first RESEARCH implementation, not a new
gate, weight, ranking or arbitrary filter. G4/G5/G10/G10.5/G12/G15/G17
consume the same documented physical route and goal-actor evidence. A past
source match is NOT proof of tomorrow's goal.
"""
from datetime import date
from urllib.parse import urlsplit


def _norm_zone(value):
    return str(value or "").strip().upper().replace(" ", "_").replace("-", "_")


def _norm_shot(value):
    return str(value or "").strip().lower().replace("_", "-").replace(" ", "-")


def _pid(value):
    value = str(value or "").strip()
    return value if value.isdigit() and int(value) > 0 else None


def _source_game_url(event):
    gid = _pid(event.get("gameId"))
    url = event.get("sourceUrl")
    if not gid or not isinstance(url, str):
        return False
    parsed = urlsplit(url)
    return (parsed.scheme == "https" and parsed.netloc == "api-web.nhle.com"
            and parsed.path == f"/v1/gamecenter/{gid}/play-by-play"
            and event.get("eventId") is not None)


def _pre_slate(event, slate_date):
    try:
        return date.fromisoformat(str(event.get("date"))) < date.fromisoformat(slate_date)
    except (TypeError, ValueError):
        return False


def scorer_situations(player, target_goalie, target_goalie_id, game_id,
                      weak_zones, slate_date, defense=None):
    """One physical situation per (zone, shot type, strength), NO cross product.

    Preserve every sourced scorer GOAL ID and every independent conceded
    GOAL ID in separate arrays; never fabricate an NHL goal or goalie-mouth
    target, and never make historical shot totals a future-scorer ranking.
    """
    import hashlib
    import json
    pid, gid, goalie_id = (_pid(player.get("id")), _pid(game_id),
                           _pid(target_goalie_id))
    if not pid or not gid or not goalie_id or not isinstance(weak_zones, dict):
        return []
    weak = {_norm_zone(z) for z in weak_zones}
    own_receipt = player.get("shotMechanism") or {}
    own = own_receipt.get("data") or {}
    goalie_receipt = target_goalie or {}
    goal = goalie_receipt.get("data") or {}
    if (str(own.get("playerId"))!=pid or own.get("slateDate")!=slate_date
        or not own_receipt.get("sourceUrl")
        or str(goal.get("goalieId"))!=goalie_id
        or not goalie_receipt.get("sourceUrl")):
        return []
    hand = str(((player.get("handedness") or {}).get("data") or {}).get("shoots") or "").upper()
    if hand not in ("L","R"):hand=None
    defense_zones = ((defense or {}).get("data") or {}).get("zoneConcessions") or {}
    goalie_by_route = {}
    for name, data in (goal.get("observedAreas") or {}).items():
        zone = _norm_zone(name)
        if zone not in weak or not isinstance(data, dict):
            continue
        for e in data.get("officialConcededGoalEvents") or []:
            if not isinstance(e, dict) or not _source_game_url(e):
                continue
            if e.get("goalieId") and _pid(e["goalieId"])!=goalie_id:
                continue
            if e.get("date") and not _pre_slate(e, slate_date):
                continue
            typ = _norm_shot(e.get("shotType"))
            if not typ:continue
            observed_hand = str(e.get("shooterHand") or "").upper()
            if hand and observed_hand in ("L","R") and hand!=observed_hand:
                continue
            goalie_by_route.setdefault((zone,typ),{})[
                (str(e["gameId"]),str(e["eventId"]))] = {
                "gameId":str(e["gameId"]), "eventId":str(e["eventId"]),
                "date":e.get("date"),"sourceUrl":e["sourceUrl"]}
    groups = {}
    for e in own.get("events") or []:
        if (not isinstance(e, dict) or e.get("type")!="goal"
            or e.get("sourceType")!="OFFICIAL_NHL_DATED_PBP_SHOT_MECHANISM"
            or _pid(e.get("scorerPlayerId"))!=pid
            or _pid(e.get("playerId") or e.get("shooterId"))!=pid
            or not _source_game_url(e) or not _pre_slate(e, slate_date)):
            continue
        typ = _norm_shot(e.get("shotType"))
        if not typ:continue
        strength = str(e.get("situationCode") or "") or None
        assisted = sorted(set(filter(None, (
            _pid(e.get("assist1PlayerId")),_pid(e.get("assist2PlayerId"))))))
        if pid in assisted:continue
        for zone in {_norm_zone(z) for z in e.get("originZones") or []} & weak:
            allowed = goalie_by_route.get((zone,typ))
            if not allowed:continue
            key = (zone,typ,strength)
            if key not in groups:
                defense_row = next((v for name,v in defense_zones.items()
                    if _norm_zone(name)==zone),None)
                groups[key] = {
                    "playerId":pid,"gameId":gid,"opponentGoalieId":goalie_id,
                    "origin":zone,"shotType":typ,"strengthCode":strength,
                    "shooterHand":hand,"officialScorerId":pid,
                    "ownGoalEvents":{},
                    "goalieConcededGoalEvents":allowed,
                    "separateG9DefenseGoalReview":bool(
                        isinstance(defense_row,dict)
                        and defense_row.get("independentGoalConcessionReview") is True),
                    "historicalGoalCountsDoNotDetermineFutureRecipient":True,
                    "notEvidenceOfTonightGoal":True,
                }
            groups[key]["ownGoalEvents"][
                (str(e["gameId"]),str(e["eventId"]))] = {
                    "gameId":str(e["gameId"]),"eventId":str(e["eventId"]),
                    "date":e["date"],"sourceUrl":e["sourceUrl"],
                    "creditedAssistIds":assisted}
    output=[]
    for (zone,typ,strength),item in sorted(groups.items(),
        key=lambda row:(row[0][0],row[0][1],str(row[0][2]))):
        scorer_events=sorted(item.pop("ownGoalEvents").values(),
            key=lambda e:(e["gameId"],e["eventId"]))
        allowed_events=sorted(item.pop("goalieConcededGoalEvents").values(),
            key=lambda e:(e["gameId"],e["eventId"]))
        credited_assists=sorted({a for event in scorer_events
            for a in event["creditedAssistIds"]})
        identity={
            "actor":pid,"targetGoalie":goalie_id,"gameId":gid,"zone":zone,
            "shotType":typ,"strength":strength,"hand":hand,
            "ownEventIds":[(x["gameId"],x["eventId"]) for x in scorer_events],
            "allowedEventIds":[(x["gameId"],x["eventId"]) for x in allowed_events],
        }
        item.update({
            "ownGoalEvents":scorer_events,
            "goalieConcededGoalEvents":allowed_events,
            "officialAssistIds":credited_assists,
            "historicalOwnGoalEventCount":len(scorer_events),
            "historicalGoalieConcededEventCount":len(allowed_events),
            "ownGoalGameId":scorer_events[0]["gameId"],
            "ownGoalEventId":scorer_events[0]["eventId"],
            "ownGoalSourceUrl":scorer_events[0]["sourceUrl"],
            "goalieConcededGoalGameId":allowed_events[0]["gameId"],
            "goalieConcededGoalEventId":allowed_events[0]["eventId"],
            "goalieConcededGoalSourceUrl":allowed_events[0]["sourceUrl"],
            "sourceEventProvenanceSha256":hashlib.sha256(
                json.dumps(identity,sort_keys=True).encode()).hexdigest(),
            "noScorerGoalieEventCartesianProduct":True,
        })
        output.append(item)
    return output


def compare_scorer_situations(a, b):
    """Symmetric pairwise physical opportunity comparison, no total-goal tie.

    SAME release area alone cannot establish a shared scoring opportunity.
    Unknown strength is never treated as proof of disjointness. Both historical
    credited scorers can be genuine finishers; don't award both a victory.
    """
    if not a or not b:
        return {"decision":"SOURCE_UNRESOLVED", "futureScorerProven":False}
    pids_a = {x["playerId"] for x in a}
    pids_b = {x["playerId"] for x in b}
    if len(pids_a)!=1 or len(pids_b)!=1 or pids_a==pids_b:
        return {"decision":"INVALID_RECIPIENT_PAIR","futureScorerProven":False}
    candidate_id = next(iter(pids_a))
    challenger_id = next(iter(pids_b))
    possible = []
    exact = []
    for x in a:
        for y in b:
            if (x["gameId"]!=y["gameId"] or x["opponentGoalieId"]!=y["opponentGoalieId"]
                or x["origin"]!=y["origin"] or x["shotType"]!=y["shotType"]):
                continue
            if (x["strengthCode"] and y["strengthCode"]
                and x["strengthCode"]!=y["strengthCode"]):
                continue
            possible.append((x,y))
            if x["strengthCode"]==y["strengthCode"]:
                exact.append((x,y))
    if not possible:
        return {"decision":"DIFFERENT_PHYSICAL_SCORING_SITUATIONS",
                "candidateId":candidate_id,"challengerId":challenger_id,
                "historicalGoalCountTiebreakUsed":False,
                "futureScorerProven":False}
    candidate_scored_and_rival_fed = any(
        challenger_id in event["creditedAssistIds"]
        for x,y in possible for event in x["ownGoalEvents"])
    rival_scored_and_candidate_fed = any(
        candidate_id in event["creditedAssistIds"]
        for x,y in possible for event in y["ownGoalEvents"])
    if candidate_scored_and_rival_fed and not rival_scored_and_candidate_fed:
        observed="CANDIDATE_SCORER_RIVAL_ASSISTANT_HISTORICAL"
    elif rival_scored_and_candidate_fed and not candidate_scored_and_rival_fed:
        observed="RIVAL_SCORER_CANDIDATE_ASSISTANT_HISTORICAL"
    else:
        observed="COMPETING_FINISHERS_UNSEPARATED"
    return {"decision":observed,"candidateId":candidate_id,
            "challengerId":challenger_id,
            "exactStrengthMatchedRoutePairs":len(exact),
            "unknownStrengthPotentialOverlap":len(possible)-len(exact),
            "historicalGoalCountTiebreakUsed":False,
            "symmetricOtherDirectionRequired":True,
            "historicalScorerVsAssistantRoleNotTonightCertainty":True,
            "futureScorerProven":False}


def scenario_gate_owners(situations):
    """One source chain supplied to existing original gate owners; no extra gate."""
    return {
        "G4":{"ownFinishingRoutes":situations},
        "G5":{"scorerGoalieGoalActionMatches":situations},
        "G6":{"historicalStrengthStates":sorted({s["strengthCode"] for s in situations if s["strengthCode"]})},
        "G9":{"independentTeamDefenseReviewed":all(s["separateG9DefenseGoalReview"] for s in situations) if situations else False},
        "G10":{"officialCreditedScorers":sorted({s["officialScorerId"] for s in situations})},
        "G10.5":{"needsSameSituationTeammateComparison":True},
        "G11":{"shotContinuationDoesNotSubstituteForScoredGoals":True},
        "G12":{"creditedAssistsNeverCountAsOwnGoals":True},
        "G15":{"observedHistoricalAssistIds":[(event["eventId"],event["creditedAssistIds"])
            for s in situations for event in s["ownGoalEvents"]]},
        "G16":{"sameChainUsedForCrossGameComparison":True},
        "G17":{"sourceContradictionsPreserved":True},
        "G18":{"originalCardLockOnly":True},
    }


def separate_direct_recipients(candidate, relevant_teammates, scorer_chains):
    """Original G10.5 redesigned around SAME real finishing situation.

    Every relevant roster challenger is reviewed once. Comparison is symmetric:
    neither player can independently 'defeat' the other using a different
    historical lane or a larger historical goal count. Scored roles are
    historical event facts, NOT predetermined future recipients.
    """
    pid = str(candidate["id"])
    own = scorer_chains.get(pid) or []
    rows = []
    unresolved = False
    for rival in relevant_teammates:
        rid = str(rival.get("id") or "")
        if not rid or rid == pid:
            continue
        their = scorer_chains.get(rid) or []
        result = compare_scorer_situations(own, their)
        decision = result["decision"]
        if decision == "DIFFERENT_PHYSICAL_SCORING_SITUATIONS":
            status = "DIFFERENT_FINISHING_OPPORTUNITY"
        else:
            # Historical setup/scorer dominance is not an actual prospective
            # guarantee; preserve reciprocal and source-unknown cases.
            status = "NO_DECISIVE_ROUTE_SEPARATION"
            unresolved = True
        rows.append({
            "challengerId":rid, "status":status,
            "decisionBasis":"ORIGINAL_G10_5_SCORER_FIRST_PHYSICAL_SITUATION",
            "sameLane":any(x.get("origin")==y.get("origin") for x in own for y in their),
            "situationComparison":result,
            "candidate": {"physicalGoalEventRoutes":len(own)},
            "challenger":{"physicalGoalEventRoutes":len(their)},
            "seasonGoalTotalsNeverRankRecipients":True,
            "samePhysicalScoringSituationRequired":True,
            "futureGoalNotGuaranteed":True,
            "sourceUrls":sorted(set(
                x.get("ownGoalSourceUrl") for x in own+their
                if x.get("ownGoalSourceUrl"))),
        })
    return (bool(own) and not unresolved), rows
