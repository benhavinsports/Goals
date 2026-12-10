"""Independent credited-goal research for every eligible skater, before G2.

Game logs identify games to inspect, not rankings or predictions. Only official
play-by-play credited goals before the slate enter the evidence pool.
"""
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from .nhl_official_inputs import NHL, normalize_goals, utc_now, official_json
from .nhl_recap_evidence import collect_annotations

def collect_player_goals(roster, goals, slate_day, fetch=official_json, workers=8, season_offset=0):
    ids = sorted({str(p["player_id"]) for p in roster if p.get("player_id")})
    day = date.fromisoformat(slate_day)
    year = day.year - (day.month < 9) - season_offset
    season = f"{year}{year+1}"
    known = {(str(g["gameId"]), str(g["eventId"])): g for g in goals}
    existing = defaultdict(set)
    for g in goals:
        if g.get("credited") and not g.get("emptyNet") and g.get("date","") < slate_day:
            existing[str(g["shooterId"])].add(str(g["gameId"]))
    receipts = {}
    def player(pid):
        url = f"{NHL}/player/{pid}/game-log/{season}/2"
        try:
            payload = fetch(url)
            rows = payload["gameLog"]
            if not isinstance(rows,list):
                raise ValueError("invalid game log")
            expected = {str(r["gameId"]):r["gameDate"] for r in rows
                        if r["gameDate"] < slate_day and r.get("goals",0)>0}
            return pid, {"source":url,"published_at":utc_now(),"expected_goal_games":expected,"log_retrieved":True}
        except (OSError, ValueError, KeyError, TypeError) as exc:
            return pid, {"source":url,"published_at":utc_now(),"log_retrieved":False,"error":str(exc),"expected_goal_games":{}}
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for pid, row in pool.map(player, ids):
            receipts[pid] = row
    needed = {}
    for pid, row in receipts.items():
        for gid, stamp in row["expected_goal_games"].items():
            if gid not in existing[pid]:
                needed[gid] = stamp
    def game(item):
        gid, stamp = item
        url = f"{NHL}/gamecenter/{gid}/play-by-play"
        try:
            raw = fetch(url)
            events = normalize_goals(raw,gid,stamp,utc_now(),url)
            info = {"game_id":gid,"date":stamp,"away_team":raw["awayTeam"]["abbrev"],"home_team":raw["homeTeam"]["abbrev"]}
            return gid, events, info, None
        except (OSError, ValueError, KeyError, TypeError) as exc:
            return gid, [], None, str(exc)
    fetched_games, new_goals, errors = [], [], {}
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for gid, events, info, error in pool.map(game, sorted(needed.items())):
            if error:
                errors[gid] = error
                continue
            fetched_games.append(info)
            for e in events:
                key = (str(e["gameId"]),str(e["eventId"]))
                if key not in known:
                    new_goals.append(e)
                    known[key] = e
                if e.get("credited") and not e.get("emptyNet"):
                    existing[str(e["shooterId"])].add(gid)
    for pid,row in receipts.items():
        row["credited_goal_games_checked"] = sorted(existing[pid])
        row["unresolved_goal_games"] = sorted(set(row["expected_goal_games"])-existing[pid])
        row["collection_complete"] = row["log_retrieved"] and not row["unresolved_goal_games"]
    return new_goals, fetched_games, {"players":receipts,"game_errors":errors,"eligible_ids":ids,
                                      "published_at":utc_now(),"season":season}
