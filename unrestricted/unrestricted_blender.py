"""Shared evidence and roster helpers. No standalone selector."""
import collections as c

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

def route_value(goal, field):
    return "_".join(str(goal.get(field) or "").strip().lower().replace("_", " ").split())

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


def grade_core(core,actual_scorer_ids_or_names):
    actual={str(v) for v in actual_scorer_ids_or_names}
    unique={str(r.get("player_id") or r["player"]):r for r in core}
    hits=sum(str(r["player"]) in actual or str(r.get("player_id")) in actual for r in unique.values())
    complete=3 <= len(core) <= 4 and len(unique)==len(core)
    return {"grade":"WIN" if complete and hits==len(core) else "LOSS","hits":hits,"required_hits":len(core),"execution_complete":complete}
