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
    """All pre-slate OFFICIAL owned GOAL actions matched to actual goalie GAs.

    A match joins two separately sourced past goals by rink origin/shot action,
    not by goalie-mouth anatomy or an inferred future game event. Each
    candidate's eligible scoring situations stay distinct by exact game,
    target goalie, strength, mechanism and original credited scorer.
    """
    pid = _pid(player.get("id"))
    gid = _pid(game_id)
    goalie_id = _pid(target_goalie_id)
    result = []
    if not pid or not gid or not goalie_id or not isinstance(weak_zones, dict):
        return result
    weak = {_norm_zone(z) for z in weak_zones}
    own_receipt = player.get("shotMechanism") or {}
    own_data = own_receipt.get("data") or {}
    goalie_receipt = target_goalie or {}
    goalie_data = goalie_receipt.get("data") or {}
    if (str(own_data.get("playerId")) != pid
        or own_data.get("slateDate") != slate_date
        or not own_receipt.get("sourceUrl")
        or str(goalie_data.get("goalieId")) != goalie_id
        or not goalie_receipt.get("sourceUrl")):
        return result
    defense_zones = ((defense or {}).get("data") or {}).get("zoneConcessions") or {}
    goalie_rows = []
    for origin, data in (goalie_data.get("observedAreas") or {}).items():
        zone = _norm_zone(origin)
        if zone not in weak or not isinstance(data, dict):
            continue
        for event in data.get("officialConcededGoalEvents") or []:
            if not isinstance(event, dict) or not _source_game_url(event):
                continue
            if event.get("goalieId") and _pid(event["goalieId"]) != goalie_id:
                continue
            if event.get("date") and not _pre_slate(event, slate_date):
                continue
            goalie_rows.append((zone, event))
    for own in own_data.get("events") or []:
        if (not isinstance(own, dict) or own.get("type") != "goal"
            or own.get("sourceType") != "OFFICIAL_NHL_DATED_PBP_SHOT_MECHANISM"
            or _pid(own.get("scorerPlayerId")) != pid
            or _pid(own.get("playerId") or own.get("shooterId")) != pid
            or not _source_game_url(own) or not _pre_slate(own, slate_date)):
            continue
        typ = _norm_shot(own.get("shotType"))
        if not typ:
            continue
        assists = sorted(set(filter(None, (
            _pid(own.get("assist1PlayerId")), _pid(own.get("assist2PlayerId"))))))
        if pid in assists:
            continue
        for own_zone in sorted({_norm_zone(z) for z in own.get("originZones") or []} & weak):
            for allowed_zone, allowed in goalie_rows:
                if allowed_zone != own_zone or _norm_shot(allowed.get("shotType")) != typ:
                    continue
                source_hand = str(((player.get("handedness") or {}).get("data") or {}).get("shoots") or "").upper()
                goalie_hand = str(allowed.get("shooterHand") or "").upper()
                if source_hand in ("L", "R") and goalie_hand in ("L", "R") and source_hand != goalie_hand:
                    continue
                defense_row = next((val for name,val in defense_zones.items()
                                    if _norm_zone(name) == own_zone), None)
                result.append({
                    "playerId": pid, "gameId": gid, "opponentGoalieId": goalie_id,
                    "origin": own_zone, "shotType": typ,
                    "strengthCode": str(own.get("situationCode") or "") or None,
                    "shooterHand": source_hand if source_hand in ("L", "R") else None,
                    "officialScorerId": pid, "officialAssistIds": assists,
                    "ownGoalGameId": str(own["gameId"]),
                    "ownGoalEventId": str(own["eventId"]),
                    "ownGoalSourceUrl": own["sourceUrl"],
                    "goalieConcededGoalGameId": str(allowed["gameId"]),
                    "goalieConcededGoalEventId": str(allowed["eventId"]),
                    "goalieConcededGoalSourceUrl": allowed["sourceUrl"],
                    "separateG9DefenseGoalReview": bool(
                        isinstance(defense_row, dict)
                        and defense_row.get("independentGoalConcessionReview") is True),
                    "historicalGoalCountsDoNotDetermineFutureRecipient": True,
                    "notEvidenceOfTonightGoal": True,
                })
    unique = {(row["origin"], row["shotType"], row["strengthCode"],
               row["ownGoalGameId"], row["ownGoalEventId"],
               row["goalieConcededGoalGameId"], row["goalieConcededGoalEventId"]):row
              for row in result}
    return sorted(unique.values(), key=lambda x:(
        x["origin"], x["shotType"], x["ownGoalGameId"], x["ownGoalEventId"]))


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
        challenger_id in x["officialAssistIds"] for x,y in possible)
    rival_scored_and_candidate_fed = any(
        candidate_id in y["officialAssistIds"] for x,y in possible)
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
        "G15":{"observedHistoricalAssistIds":[(s["ownGoalEventId"],s["officialAssistIds"]) for s in situations]},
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
