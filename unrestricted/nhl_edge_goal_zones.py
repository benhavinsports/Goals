"""NHL EDGE goal-location evidence for the Unrestricted G0-G10 engine.

Only credited goals are used:
- skater profiles read the NHL EDGE "goals" count by rink area;
- goalie profiles read the "goalsAgainst" count by rink area.

SOG, shots against, saves, save percentage and percentiles are deliberately
not used as selection evidence. The area describes where a credited goal
originated on the rink, not where the puck struck the goal mouth.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

try:
    from .nhl_official_inputs import NHL, official_json
except ImportError:
    from nhl_official_inputs import NHL, official_json


def utc_now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def parse_goal_zones(payload, kind: str, player_id: str, source: str, published_at: str):
    """Normalize NHL EDGE credited-goal counts without reading attempt fields."""
    data = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(data, dict):
        raise ValueError("NHL EDGE response has no data object")
    player = data.get("player")
    if isinstance(player, dict) and player.get("id") is not None:
        if str(player["id"]) != str(player_id):
            raise ValueError("NHL EDGE player identity mismatch")
    rows = data.get("shotLocationDetails")
    if not isinstance(rows, list) or not rows:
        raise ValueError("NHL EDGE shotLocationDetails is missing or empty")

    normalized = []
    seen = set()
    field = "goalsAgainst" if kind == "goalie" else "goals"
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("NHL EDGE area row is not an object")
        area = row.get("area")
        goals = row.get(field)
        if not isinstance(area, str) or not area.strip():
            raise ValueError("NHL EDGE area identity is missing")
        if type(goals) is not int or goals < 0:
            raise ValueError(f"NHL EDGE {field} is not a nonnegative integer")
        area = area.strip()
        if area in seen:
            raise ValueError("NHL EDGE area appears more than once")
        seen.add(area)
        normalized.append({"area": area, "goals" if kind == "skater" else "goals_against": goals})
    if not normalized:
        raise ValueError("NHL EDGE contains no valid credited-goal areas")
    return {
        "player_id": str(player_id),
        "kind": kind.upper(),
        "source": source,
        "published_at": published_at,
        "source_type": "NHL_EDGE_SKATER_CREDITED_GOALS_BY_AREA" if kind == "skater"
            else "NHL_EDGE_GOALIE_CREDITED_GOALS_AGAINST_BY_AREA",
        "scope": "CURRENT_2026_27_REGULAR_SEASON",
        "zones": normalized,
        "total_goals": sum(x["goals" if kind == "skater" else "goals_against"] for x in normalized),
        "decision_fields_used": ["goals" if kind == "skater" else "goalsAgainst"],
        "attempt_or_save_fields_used": [],
        "area_semantics": "credited goal origin area on rink; not goal-mouth impact location",
    }


def collect_edge_profiles(player_ids, kind: str, fetch=official_json, observed_at=utc_now, workers=6):
    """Collect one independently receipted NHL EDGE goal-area profile per ID."""
    if kind not in {"goalie", "skater"}:
        raise ValueError("kind must be goalie or skater")
    ids = sorted({str(pid) for pid in player_ids if pid is not None and str(pid)})
    def one(pid):
        url = f"{NHL}/edge/{kind}-shot-location-detail/{pid}/now"
        try:
            payload = fetch(url)
            stamp = observed_at()
            return pid, parse_goal_zones(payload, kind, pid, url, stamp), None
        except Exception as exc:
            return pid, None, {"player_id": pid, "kind": kind,
                               "source": url, "reason": f"{type(exc).__name__}: {exc}"[:300]}
    with ThreadPoolExecutor(max_workers=max(1, min(workers, len(ids) or 1))) as pool:
        results = list(pool.map(one, ids))
    profiles = {pid: profile for pid, profile, error in results if profile}
    errors = [error for pid, profile, error in results if error]
    return profiles, errors
