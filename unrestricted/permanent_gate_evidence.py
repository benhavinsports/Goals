"""December 9 permanent Unrestricted gate evidence helpers.

No overall goalie save rate, total goals shortcut, shot-volume scorer ranking,
historical head-to-head condition or inferred goal-mouth target.
"""
from collections import Counter
from datetime import date

def normalize_lane(value):
    if not isinstance(value, str):
        return None
    lane = "_".join(value.strip().lower().replace("-", " ").replace("_", " ").split())
    aliases = {"left_circle":"l_circle","right_circle":"r_circle",
               "left_point":"l_point","right_point":"r_point",
               "left_net_side":"l_net_side","right_net_side":"r_net_side",
               "outside_left":"outside_l","outside_right":"outside_r"}
    return aliases.get(lane,lane) or None

def edge_rows(payload):
    data = payload.get("data", payload)
    result = {}
    for row in data.get("shotLocationDetails", []):
        area = row.get("area")
        if not isinstance(area, str) or not area or area.lower() in {"all", "total", "overall"}:
            continue
        saves, goals, shots = (row.get(k) for k in ("saves", "goalsAgainst", "shotsAgainst"))
        if not all(type(v) is int and v >= 0 for v in (saves, goals, shots)):
            continue
        if shots != saves + goals or not shots:
            continue
        pct = row.get("savePctg", saves / shots)
        if not isinstance(pct, (int, float)) or not 0 <= pct <= 1:
            continue
        result[normalize_lane(area)] = {"saves": saves, "goalsAgainst": goals, "shotsAgainst": shots, "savePctg": pct, "leaguePercentile": row.get("savePctgPercentile")}
    return result

def collect_goalie_edge(games, slate_day, fetch, observed_at):
    day = date.fromisoformat(slate_day)
    start = day.year - (day.month < 9)
    season = f"{start}{start+1}"
    profiles = {}
    errors = []
    for pid in sorted({str(g[k]) for g in games for k in ("home_goalie","away_goalie") if g.get(k)}):
        url = f"https://api-web.nhle.com/v1/edge/goalie-shot-location-detail/{pid}/{season}/2"
        try:
            rows = edge_rows(fetch(url))
            if not rows:
                raise ValueError("no validated EDGE area rows")
            profiles[pid] = {"areas": rows, "source": url, "published_at": observed_at()}
        except (ValueError, TypeError, KeyError, OSError) as exc:
            errors.append({"goalie": pid, "source": url, "reason": str(exc)})
    return profiles, errors

def target_lane(game, profiles):
    """Compare like-for-like EDGE areas; report both goalie profiles.

    Operational comparison: lowest published zone save-rate peer percentile (where available), then zone save rate among zones with a credited
    concession, then more goals allowed in that same zone. Exact ties remain
    explicit; no global totals, arbitrary weights or team-strength fallback.
    """
    candidates = []
    for side, other in (("home","away"),("away","home")):
        pid = str(game.get(other+"_goalie") or "")
        profile = profiles.get(pid, {})
        for area, row in profile.get("areas", {}).items():
            if row["goalsAgainst"] > 0:
                candidates.append({"side":side,"goalie":pid,"lane":normalize_lane(area),**row,
                                   "source":profile.get("source"),"published_at":profile.get("published_at")})
    if not all(profiles.get(str(game.get(k)), {}).get("areas") for k in ("home_goalie","away_goalie")) or not candidates:
        return None, candidates
    # Compare only regions actually reported for both opponents.
    common = set(profiles[str(game["home_goalie"])]["areas"]) & set(profiles[str(game["away_goalie"])]["areas"])
    candidates = [c for c in candidates if c["lane"] in common]
    if not candidates:
        return None, candidates
    key = lambda c: (c["leaguePercentile"] if isinstance(c.get("leaguePercentile"), (int,float)) else 1, c["savePctg"], -c["goalsAgainst"])
    best = min(map(key,candidates))
    tied = [c for c in candidates if key(c)==best]
    return (tied[0] if len(tied)==1 else None), candidates

def position_group(value):
    v = str(value or "").upper()
    if v in {"C","L","R","LW","RW","F","FORWARD"}:
        return "F"
    if v in {"D","DEFENSE","DEFENSEMAN"}:
        return "D"
    return None

def strength(situation, shooter_is_home):
    code = str(situation or "")
    if len(code)!=4 or not code.isdigit() or code[0]!="1" or code[-1]!="1":
        return None
    own, opp = (int(code[2]),int(code[1])) if shooter_is_home else (int(code[1]),int(code[2]))
    return "EV" if own==opp else "PP" if own>opp else "PK"

def lane(event):
    """Only an explicitly sourced EDGE-equivalent area is accepted.
    Rink coordinates alone do not identify the proprietary EDGE area boundary.
    """
    return event.get("edgeArea") if event.get("edgeAreaSource") else None

def archetype(event, action):
    """Use documented finishing mechanism plus spatial/context evidence.
    A bare shot label is not a complete shooter archetype.
    """
    area = lane(event)
    if not area or not action:
        return None
    origin = event.get("opportunityOrigin")
    if origin in {"rebound","rush"}:
        return origin
    if action in {"put_back","deflection","one_timer"}:
        return action
    return f"{area}:{action}"

def handed_position_counts(events, selected_lane, hand):
    counts = Counter({k:0 for k in ("left_F","right_F","left_D","right_D")})
    unclassified = []
    for e in events:
        if lane(e)!=selected_lane:
            continue
        h, p = hand(e), position_group(e.get("shooterPosition"))
        if h and p:
            counts[f"{h}_{p}"] += 1
        else:
            unclassified.append(e)
    return dict(counts), unclassified

def mechanism_match(own_target, goalie_target):
    if not goalie_target:
        return "UNCLASSIFIED_GOALIE_TARGET"
    if not own_target:
        return "FLAG_UNKNOWN_SKATER_NET_ENTRY"
    return "DIRECT" if own_target==goalie_target else "CONFLICT"
