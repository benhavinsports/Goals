"""Source-backed alignment helpers for Unrestricted G0–G6.

Shot-origin zones, release actions and goalie net-entry targets are independent
observations. Reviewed event tags are annotations of official goal IDs, not
instructions to advance or rank a player.
"""
from collections import Counter

try:
    from .unrestricted_blender import route_value
except ImportError:
    from unrestricted_blender import route_value

VERSION = "walkthrough_v1"
# Shooting areas on the offensive face of the goal line. Keep all measurements
# in the G0 receipt, including behind-net and neutral-zone context.
NON_SHOOTING_AREAS = {"behind_the_net", "beyond_red_line", "offensive_neutral_zone"}


def norm(value):
    return route_value({"v": value}, "v")


def group(position):
    p = norm(position)
    if p in {"d", "ld", "rd", "defense", "defenceman", "defenseman", "defensemen"}:
        return "D"
    if p in {"c", "l", "r", "lw", "rw", "f", "forward", "center", "left_wing", "right_wing"}:
        return "F"
    return None


def strength(value):
    k = norm(value)
    if k in {"ev", "even_strength", "5v5", "4v4", "3v3"}:
        return "EV"
    if k in {"pp", "power_play", "pp1", "pp2", "5v4", "5v3", "4v3"}:
        return "PP"
    if k in {"sh", "shorthanded", "short_handed", "pk"}:
        return "SH"
    return "unknown"


def zone(event):
    # EDGE publishes shot origins; an event's lane must be separately annotated.
    # Neither shot-origin coordinates nor a chart bucket encode net entry.
    return norm(event.get("shotOriginZone") or event.get("goalZone"))


def route_action(event):
    # PBP "slap", "snap" and "wrist" do not distinguish a one-timer from a hold.
    # Use an independently reviewed finishing action; no officialShotType fallback.
    return norm(event.get("finishingAction"))


def target(event):
    return norm(event.get("goalieTarget"))


def source_area_rows(payload):
    zones = {}
    for row in payload.get("shotLocationDetails", []):
        area = norm(row.get("area"))
        saves, shots, goals = (row.get(k) for k in ("saves", "shotsAgainst", "goalsAgainst"))
        pct, rank = row.get("savePctg"), row.get("savePctgPercentile")
        if (not area or not all(type(i) is int for i in (saves, shots, goals))
                or shots <= 0 or min(saves, goals) < 0 or saves + goals != shots
                or not isinstance(pct, (int, float)) or abs(saves / shots - pct) > 0.000002
                or not isinstance(rank, (int, float)) or not 0 <= rank <= 1):
            continue
        if area in zones:
            raise ValueError("duplicate NHL EDGE shot-location area")
        zones[area] = dict(shots=shots, saves=saves, goals=goals, save_pct=pct,
                           league_percentile=rank)
    return zones


def select_edge_zone(profiles):
    """Compare the two goalie receipts; never select on raw total concessions."""
    if set(profiles) != {"home", "away"} or not all(p.get("zones") for p in profiles.values()):
        return None, None
    candidates = []
    for side, row in profiles.items():
        other = profiles["away" if side == "home" else "home"]["zones"]
        for area, stat in row["zones"].items():
            peer = other.get(area)
            if (area in NON_SHOOTING_AREAS or not peer or not stat["goals"]
                    or stat["save_pct"] >= peer["save_pct"]):
                continue
            # Relative vulnerability first; larger tracked sample supports a
            # choice between equally unusual zones. No minimum-volume veto.
            order = (stat["league_percentile"], -stat["shots"],
                     -(peer["save_pct"] - stat["save_pct"]))
            candidates.append((order, side, area))
    if not candidates:
        return None, None
    candidates.sort()
    if len(candidates) > 1 and candidates[0][0] == candidates[1][0]:
        return None, None
    return tuple(candidates[0][1:])


def event_key(event):
    return [str(event["gameId"]), str(event["eventId"])]


def player_archetype_events(events, selected_zone):
    tagged = [e for e in events if norm(e.get("shooterArchetype"))]
    in_lane = [e for e in tagged if zone(e) == selected_zone and not e.get("zoneBoundary")]
    return tagged, in_lane


def profile_counts(events, sourced_hand):
    c = Counter()
    unknown = []
    for e in events:
        h, p = sourced_hand(e), group(e.get("shooterPosition"))
        if h and p:
            c[f"{h}_{p}"] += 1
        else:
            unknown.append(event_key(e))
    return {key: c[key] for key in ("left_F", "right_F", "left_D", "right_D")}, unknown


def exact_defense_rows(events, *, selected_zone, action, hand, pos, sourced_hand):
    return [e for e in events if e.get("goalieId")
            and zone(e) == selected_zone and route_action(e) == action
            and group(e.get("shooterPosition")) == pos and sourced_hand(e) == hand]


def defense_summary(events):
    direct = [e for e in events if not e.get("zoneBoundary")]
    boundary = [e for e in events if e.get("zoneBoundary")]
    return {
        "direct_credited_goals": len({tuple(event_key(e)) for e in direct}),
        "direct_by_strength": dict(Counter(strength(e.get("strength")) for e in direct)),
        "edge_credited_goals": len({tuple(event_key(e)) for e in boundary}),
        "edge_by_strength": dict(Counter(strength(e.get("strength")) for e in boundary)),
        "direct_event_ids": [event_key(e) for e in direct],
        "edge_event_ids": [event_key(e) for e in boundary],
    }
