"""Goal-only unrestricted route evidence. Historical concessions are patterns, not rates.
Selection requires independently evaluated recipient evidence; partial routes are retained.
CLI: python unrestricted_blender.py ledger.json roster.json YYYY-MM-DD
"""
import argparse
import collections as c
import json

def goal_zone(e):
    """Return an explicit or broad coordinate-derived zone for a credited goal.

    PBP snapshots store rink coordinates in shot_origin_xy. These broad
    bands are derived goal-origin zones, not proprietary NHL EDGE polygons or
    inferred glove/blocker/five-hole locations.
    """
    explicit = e.get("goalZone")
    if isinstance(explicit, str) and explicit.strip():
        return explicit.strip().lower().replace(" ", "_")

    xy = e.get("shot_origin_xy") or e.get("shotOriginXY")
    if isinstance(xy, (list, tuple)) and len(xy) >= 2:
        x, y = xy[0], xy[1]
    else:
        x, y = e.get("x"), e.get("y")
    if x is not None and y is not None:
        try:
            x, y = abs(float(x)), abs(float(y))
        except (TypeError, ValueError):
            x = y = None
        if x is not None and y is not None:
            return ("crease" if x >= 82 and y <= 9 else
                    "inner_slot" if x >= 65 and y <= 15 else
                    "outer_slot" if x >= 45 and y <= 23 else
                    "wide" if x >= 45 else "high")

    edge_area = e.get("edgeArea")
    if isinstance(edge_area, str) and edge_area.strip() and e.get("edgeAreaSource"):
        return edge_area.strip().lower().replace(" ", "_")
    return None

def historical_evidence(ledger, slate_date):
    own,goalies,defenses=(c.defaultdict(list) for _ in range(3))
    games = ledger.get("historicalGameMeta", {})
    for e in ledger.get("historicalOfficialPbpEvents", []):
        if e.get("type")!="goal" or not e.get("date") or e["date"]>=slate_date or e.get("credited") is False or not e.get("shooterId"): continue
        if e.get("published_at") and e["published_at"][:10]>=slate_date: continue
        game_id = e.get("gameId")
        m = games.get(str(game_id), games.get(game_id, {}))
        a,h,t=map(str,(m.get("awayTeamId"),m.get("homeTeamId"),e.get("ownerTeamId")))
        opponent=h if t==a and a!="None" else a if t==h and h!="None" else None
        r=dict(e,goalZone=goal_zone(e))
        own[str(e["shooterId"])].append(r)
        if e.get("goalieId") and not e.get("emptyNet"):
            goalies[str(e["goalieId"])].append(r)
        if opponent: defenses[opponent].append(r)
    return own,goalies,defenses

def compare(goal,register,fields):
    out=[]
    for e in register:
        def norm(v): return str(v).strip().lower().replace(" ","_")
        supported=[k for k in fields if goal.get(k) is not None and e.get(k) is not None and norm(goal[k]) and norm(goal[k])==norm(e[k])]
        if supported: out.append({"event":e,"supported":supported})
    return out

def creators(e):
    return {str(v) for v in (e.get("creatorIds") or [e.get("assist1PlayerId"),e.get("assist2PlayerId")]) if v is not None}

def route_value(goal, field):
    return "_".join(str(goal.get(field) or "").strip().lower().replace("_", " ").split())

def evaluate(ledger,roster,slate_date):
    own,goalies,defenses=historical_evidence(ledger,slate_date)
    rows=[]
    def norm(v): return str(v).strip().lower().replace(" ","_")
    def peers(p):
        return [q for q in roster if q["team"]==p["team"] and str(q["goalie"])==str(p["goalie"]) and str(q["player_id"])!=str(p["player_id"])]
    for p in roster:
        pid,g=str(p["player_id"]),str(p["goalie"])
        opponent=p.get("opponent_team_id",p.get("opponentTeamId"))
        routes=[]
        for e in own[pid]:
            routes.append({"goal":e,"goalie_witnesses":compare(e,goalies[g],("goalZone","goalieTarget","delivery","finishingAction")),"defense_witnesses":compare(e,defenses[str(opponent)],("opportunityOrigin","defensiveBreakdown"))})
        for r in routes:
            e=r["goal"]
            partners=[q for q in peers(p) if str(q["player_id"]) in creators(e)]
            same_unit=[q for q in partners if p.get("projected_unit") is not None and str(p["projected_unit"]).strip() and p["projected_unit"]==q.get("projected_unit")]
            competitors=[]
            for q in peers(p):
                for v in own[str(q["player_id"])]:
                    shared=creators(e)&creators(v)
                    if shared and e.get("delivery") and v.get("delivery") and norm(e["delivery"])==norm(v["delivery"]):
                        competitors.append({"player":q["player"],"shared_creators":sorted(shared),"goal":v})
            r["projected_creators"]=[q["player"] for q in partners]
            r["same_unit_creators"]=[q["player"] for q in same_unit]
            r["competitors"]=competitors
            # Experimental hypothesis, not verified future ownership.
            r["recipient_supported"]=bool(same_unit or e.get("selfCreated") is True or norm(e.get("delivery")) in ("self_recovery","own_rebound","self_created"))
            # Keep evidence dimensions separate: missing evidence is not negative evidence.
            r["goalie_patterns"]=[w["supported"] for w in r["goalie_witnesses"]]
            r["defense_patterns"]=[w["supported"] for w in r["defense_witnesses"]]
            # Do not promote historical creator overlap without present deployment.
            r["joint_goalie"] = any(
                {"finishingAction", "goalieTarget"} <= set(w["supported"])
                for w in r["goalie_witnesses"]
            )
            r["joint_defense"]=any({"opportunityOrigin","defensiveBreakdown"}<=set(w["supported"]) for w in r["defense_witnesses"])
            r["aligned"]=bool(r["recipient_supported"] and r["joint_goalie"] and r["joint_defense"])
            r["competition_status"]="contested" if competitors else "no_documented_competitor"
            r["evidence_status"]="supported_hypothesis" if r["aligned"] else "partial" if r["goalie_witnesses"] or r["defense_witnesses"] else "unknown"
        rows.append({"game_id":p.get("game_id",p.get("gameId")), "team":p["team"],"player":p["player"],"player_id":pid,"goalie":g,"opponent_team_id":opponent,"routes":routes,"recipient_status":"projected_candidate" if any(r["aligned"] for r in routes) else "unresolved"})
    opportunities = current_routes(ledger, roster, slate_date)
    for row in rows:
        row["current_routes"] = opportunities[(str(row["game_id"]), str(row["team"]), str(row["player_id"]))]
        for route in row["current_routes"]:
            route["goal_route_evidence"] = finishing_evidence(route["play"], row["routes"])
        row["recipient_status"] = recipient_status(row)
    return rows

def game_key(row):
    if row.get("game_id") is not None:
        return str(row["game_id"])
    if str(row.get("team")).isdigit() and str(row.get("opponent_team_id")).isdigit():
        return "|".join(sorted((str(row["team"]),str(row["opponent_team_id"]))))
    return None

def utc_instant(value):
    from datetime import datetime
    try:
        timestamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (AttributeError, ValueError):
        return None
    return timestamp if timestamp.utcoffset() is not None else None


def current_routes(ledger, roster, slate_date):
    """Join today's expected plays to current unit assignments by hockey role."""
    roles = ledger.get("deployments", [])
    plays = ledger.get("opportunities", [])
    result = c.defaultdict(list)
    as_of = utc_instant(ledger.get("as_of"))
    for play in plays:
        cutoff = utc_instant(play.get("start_utc"))
        published = utc_instant(play.get("published_at"))
        if not (cutoff and published and play.get("source")) or (not ledger.get("whole_slate") and published >= cutoff):
            continue
        if not as_of or published > as_of or (not ledger.get("whole_slate") and as_of >= cutoff) or play.get("date") != slate_date:
            continue
        keys = ("game_id", "team", "unit")
        if any(not str(play.get(k) or "").strip() for k in keys):
            continue
        if not (play.get("finishing_role") and play.get("action")):
            continue
        eligible = {str(p["player_id"]) for p in roster
                    if str(p.get("game_id", p.get("gameId"))) == str(play["game_id"])
                    and str(p["team"]) == str(play["team"])}
        occupants = c.defaultdict(set)
        for role in roles:
            pid = str(role.get("player_id"))
            if pid not in eligible or any(str(role.get(k)) != str(play[k]) for k in keys):
                continue
            observed = utc_instant(role.get("published_at"))
            if role.get("date") == slate_date and role.get("source") and observed and observed <= as_of:
                occupants[role.get("role")].add(pid)
        finishers = occupants[play["finishing_role"]]
        setup = occupants.get(play.get("setup_role"), set())
        historical_projection = (
            play.get("role_projection_method")
            == "HISTORICAL_CREDITED_GOAL_CHAIN_JOINED_TO_DATED_PROJECTED_LINE_UNIT"
        )
        if historical_projection:
            # These are separate hypotheses derived from individual credited
            # events. A unit mate is not a co-finisher on every event-derived
            # route; keep their independently evidenced routes for comparison.
            goal = play.get("historical_goal_reference") or {}
            credited_finisher = str(goal.get("scorerId") or "")
            finishers = finishers & {credited_finisher} if credited_finisher else set()
            setup = setup & {str(p) for p in (play.get("setup_player_ids") or [])}
        # Preserve both current finishers and credited setup players through G7.
        # G8, not deployment or creation, makes the final finisher/assister decision.
        for pid in sorted(finishers | setup):
            is_finisher = pid in finishers
            setup_ids = sorted(setup if not is_finisher else setup - {pid})
            setup_status = (
                "setup_identified" if setup_ids else "setup_unresolved"
            ) if play.get("setup_role") else "not_required"
            if not is_finisher:
                status = "setup_candidate"
            elif len(finishers) > 1:
                status = "shared_finishing_role"
            elif historical_projection:
                status = "projected_candidate"
            else:
                status = "recipient_identified"
            result[(str(play["game_id"]), str(play["team"]), pid)].append({
                "play": play, "status": status,
                "candidate_role": "finisher" if is_finisher else "setup",
                "setup_status": setup_status,
                "setup_player_ids": setup_ids,
                "finishing_player_ids": sorted(finishers)})
    return result


def finishing_evidence(play, routes):
    """Join current deployment to the relevant action, not any historical goal.

    Preserve candidate and concession witnesses separately. A player need not
    have scored in the same target before to demonstrate the finishing action.
    Shot-origin zones and a role assignment cannot prove how a goalie was beaten.
    """
    action = route_value(play, "action")
    target = route_value(play, "goalie_target") or route_value(play, "goalieTarget")
    related = [r for r in routes
               if action and action == route_value(r["goal"], "finishingAction")]
    concessions = {}
    for route in related:
        for witness in route["goalie_witnesses"]:
            e = witness["event"]
            observed_target = route_value(e, "goalieTarget")
            if ("finishingAction" not in witness["supported"] or not observed_target
                    or (target and target != observed_target)):
                continue
            # Expose evidence; this collection is not a ranking.
            key = (e.get("gameId"), e.get("eventId"), e.get("shooterId"), e.get("date"),
                   observed_target, route_value(e, "delivery"))
            concessions[key] = e
    return {
        "player_goals": [r["goal"] for r in related],
        "goalie_concessions": list(concessions.values()),
        "support": "documented" if related and concessions else "incomplete",
    }


def current_finishing_plays(row):
    """Diagnostic candidates need a current role tied to documented goal evidence."""
    return [route for route in row.get("current_routes", [])
            if route.get("status") in ("recipient_identified", "shared_finishing_role", "projected_candidate")
            and route.get("goal_route_evidence", {}).get("support") == "documented"]


def recipient_status(row):
    plays = current_finishing_plays(row)
    if any(p.get("status") == "recipient_identified" for p in plays):
        return "recipient_identified"
    if plays:
        return "projected_candidate"
    return "unresolved"


def decide_recipients(rows, places=4):
    """Compare supported current play recipients without ranking goal counts.

    A unique current finishing assignment takes precedence over a shared assignment.
    Within an otherwise indistinguishable group, retain the unresolved alternatives
    explicitly rather than introduce a statistical or arbitrary tie-break.
    """
    if places not in (3, 4):
        raise ValueError("Unrestricted Core capacity must be 3 or 4")
    candidates = {}
    for row in rows:
        status = recipient_status(row)
        if status == "unresolved":
            continue
        pid = str(row["player_id"])
        previous = candidates.get(pid)
        if previous is None or (recipient_status(previous) != "recipient_identified"
                                and status == "recipient_identified"):
            candidates[pid] = row
    unique = [row for row in candidates.values()
              if recipient_status(row) == "recipient_identified"]
    shared = [row for row in candidates.values()
              if recipient_status(row) == "projected_candidate"]
    survivors = unique + shared
    if len(unique) > places:
        return survivors, [], unique
    selected = list(unique)
    # A valid three- or four-player Core need not absorb less specific projections.
    if len(selected) >= 3:
        return survivors, selected, []
    available = places - len(selected)
    if len(shared) <= available:
        selected.extend(shared)
        return survivors, selected, []
    return survivors, selected, shared


def select_core(rows):
    """Legacy CLI assembles diagnostic candidates, not a certified 11-gate Core."""
    survivors, selected, competing = decide_recipients(rows)
    core = selected if 3 <= len(selected) <= 4 else []
    return {"survivors": survivors, "qualified_count": len(survivors), "core": [],
            "diagnostic_core": core, "certified": False,
            "methodology_status": "diagnostic_cli_not_full_g0_g10",
            "resolved_player_ids": [p["player_id"] for p in selected],
            "competing_player_ids": [p["player_id"] for p in competing],
            "selection_status": "diagnostic_candidates_assembled" if core else
                "recipient_choice_open" if competing else "awaiting_recipients",
            "boundary_tie": bool(competing), "unresolved_games": [
                {"game": game_key(p), "player": p["player"], "route": r}
                for p in rows for r in p.get("current_routes", [])
                if r["status"] != "recipient_identified"
                or r.get("goal_route_evidence", {}).get("support") != "documented"],
            "missing_game_identity": [p["player"] for p in rows if game_key(p) is None],
            "grade": None}


def grade_core(core,actual_scorer_ids_or_names):
    actual={str(v) for v in actual_scorer_ids_or_names}
    unique={str(r.get("player_id") or r["player"]):r for r in core}
    hits=sum(str(r["player"]) in actual or str(r.get("player_id")) in actual for r in unique.values())
    complete=3 <= len(core) <= 4 and len(unique)==len(core)
    return {"grade":"WIN" if complete and hits==len(core) else "LOSS","hits":hits,"required_hits":len(core),"execution_complete":complete}

if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    for k in ("ledger","roster","date"):parser.add_argument(k)
    args=parser.parse_args()
    with open(args.ledger) as f: ledger=json.load(f)
    with open(args.roster) as f: roster=json.load(f)
    rows=evaluate(ledger,roster,args.date)
    print(json.dumps({"date":args.date,"evaluated":rows,**select_core(rows)},indent=2))
