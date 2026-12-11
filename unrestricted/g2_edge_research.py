"""NHL EDGE skater goal-origin evidence for G2.

G2 compares a skater's own credited goals by rink-origin area with the
opponent-goalie weakness lane selected at G0. It does not require same-goalie
history, recap wording, shot-volume ranking, or goal-mouth anatomy.
"""
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from .nhl_official_inputs import NHL, official_json, utc_now
from .permanent_gate_evidence import normalize_lane

def collect(roster, fetch=official_json, observed_at=utc_now, workers=8):
    players = sorted({str(p["player_id"]) for p in roster if p.get("player_id")})
    slate_day = next((p.get("slate_date") for p in roster if p.get("slate_date")), None)
    if not slate_day:
        slate_day = date.today().isoformat()
    day = date.fromisoformat(slate_day)
    season_start = day.year if day.month >= 9 else day.year - 1
    season = f"{season_start}{season_start + 1}"
    profiles, errors = {}, {}
    def one(pid):
        url = f"{NHL}/edge/skater-shot-location-detail/{pid}/{season}/2"
        try:
            payload = fetch(url)
            data = payload.get("data", payload) if isinstance(payload, dict) else None
            if not isinstance(data, dict):
                raise ValueError("NHL EDGE skater response not a statistics object")
            player = data.get("player")
            if isinstance(player, dict) and player.get("id") is not None and str(player["id"]) != pid:
                raise ValueError("NHL EDGE skater result player ID mismatch")
            rows = data.get("shotLocationDetails")
            if not isinstance(rows, list):
                raise ValueError("NHL EDGE skater response has no shotLocationDetails")
            areas = {}
            for row in rows:
                zone = normalize_lane(row.get("area")) if isinstance(row, dict) else None
                goals, sog = row.get("goals"), row.get("sog") if isinstance(row, dict) else (None, None)
                if not zone or type(goals) is not int or type(sog) is not int or goals < 0 or sog < 0 or goals > sog:
                    continue
                areas[zone] = {
                    "goals": goals,
                    "sog": sog,
                    "source": url,
                }
            if not areas:
                raise ValueError("NHL EDGE returned no usable skater goal-origin areas")
            return pid, {
                "playerId": pid,
                "source": url,
                "published_at": observed_at(),
                "scope": "NHL_EDGE_SKATER_OWN_GOALS_BY_RINK_ORIGIN",
                "areas": areas,
                "sourceType": "NHL_EDGE_OFFICIAL_SKATER_GOAL_ORIGIN",
            }, None
        except Exception as exc:
            return pid, None, f"{type(exc).__name__}: {exc}"
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for pid, profile, error in pool.map(one, players):
            if profile:
                profiles[pid] = profile
            else:
                errors[pid] = error
    return profiles, {
        "requested": len(players),
        "collected": len(profiles),
        "failed": errors,
        "source": "https://api-web.nhle.com/v1/edge/skater-shot-location-detail/{playerId}/${season}/2",
    }

def merge_scouting_events(ledger, roster):
    """Join the persistent scouting ledger's goal annotations back by event ID."""
    from nhl_true_blender_engine.scouting_ledger import build
    scouting = build(ledger, roster)
    by_event = {}
    for profile in scouting.get("skaters", {}).values():
        for goal in profile.get("goals", []):
            key = str(goal.get("gameId")), str(goal.get("eventId"))
            if all(key):
                by_event[key] = goal
    fields = (
        "officialShotType", "finishingAction", "goalieTarget", "opportunityOrigin",
        "delivery", "edgeArea", "edgeAreaSource", "shooterArchetype",
        "shooterArchetypeSource", "shooterHandedness", "shooterHandednessSource",
        "shooterHandednessPublishedAt", "shot_origin_xy",
    )
    joined = 0
    for event in ledger.get("historicalOfficialPbpEvents", []):
        key = str(event.get("gameId")), str(event.get("eventId"))
        extra = by_event.get(key)
        if not extra:
            continue
        for field in fields:
            if event.get(field) in (None, "", [] ) and extra.get(field) not in (None, "", []):
                event[field] = extra[field]
                joined += 1
    ledger["scouting_ledger"] = scouting
    return {"scouting_players": len(scouting.get("skaters", {})),
            "scouting_goal_events": len(by_event),
            "event_fields_joined": joined,
            "as_of": scouting.get("as_of")}
