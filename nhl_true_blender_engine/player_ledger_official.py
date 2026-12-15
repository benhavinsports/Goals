"""Season-to-date NHL evidence for the published ledger only, never gate input."""
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
import json
import time
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

API = "https://api-web.nhle.com/v1"


def get(path):
    for retry in range(3):
        try:
            with urlopen(Request(API + path, headers={"User-Agent": "Mozilla/5.0"}), timeout=12) as r:
                return json.load(r)
        except (OSError, ValueError):
            if retry == 2:
                raise
            time.sleep(retry + 1)


def name(row):
    return " ".join(row.get(k, {}).get("default", "") for k in ("firstName", "lastName")).strip()


def extract(game, captured):
    teams = {game[key]["id"]: game[key].get("abbrev") for key in ("homeTeam", "awayTeam")}
    ids = {str(p["playerId"]): {**p, "team": teams.get(p.get("teamId"))}
           for p in game.get("rosterSpots", [])}
    rows = []
    for play in game.get("plays", []):
        period = play.get("periodDescriptor", {})
        d = play.get("details", {})
        if play.get("typeDescKey") != "goal" or period.get("periodType") == "SO" or not d.get("scoringPlayerId"):
            continue
        shooter = str(d["scoringPlayerId"])
        goalie = str(d["goalieInNetId"]) if d.get("goalieInNetId") else None
        code = play.get("situationCode")
        own_home = d.get("eventOwnerTeamId") == game["homeTeam"]["id"]
        strength = None
        if isinstance(code,str) and len(code) == 4 and code.isdigit():
            own, opp = (int(code[2]),int(code[1])) if own_home else (int(code[1]),int(code[2]))
            strength = "EV" if own == opp else "PP" if own > opp else "PK"
        gid = str(game["id"])
        rows.append({
            "gameId": gid, "eventId": play["eventId"], "date": game["gameDate"],
            "shooterId": shooter, "goalieId": goalie, "shooterName": name(ids.get(shooter, {})),
            "shooterLastName": ids.get(shooter, {}).get("lastName", {}).get("default"),
            "shooterPosition": ids.get(shooter, {}).get("positionCode"),
            "officialShotType": d.get("shotType"), "shot_origin_xy": [d["xCoord"],d["yCoord"]] if "xCoord" in d and "yCoord" in d else None,
            "strength": strength, "situationCode": code, "period": period.get("number"),
            "timeInPeriod": play.get("timeInPeriod"), "emptyNet": not goalie,
            "assistIds": [d[k] for k in ("assist1PlayerId","assist2PlayerId") if d.get(k)],
            "source": f"{API}/gamecenter/{gid}/play-by-play", "clip": d.get("highlightClipSharingUrl"),
            "trackingReplay": play.get("pptReplayUrl"), "observed_at": captured,
        })
    period = (game.get("periodDescriptor") or {}).get("periodType")
    away, home = game["awayTeam"].get("score"), game["homeTeam"].get("score")
    if game.get("gameState") not in {"OFF", "FINAL"} or type(away) is not int or type(home) is not int or len(rows) != away + home - (period == "SO"):
        raise ValueError(f"Official scoring count did not reconcile for {game['id']}")
    return rows, ids


def record_roster_history(history, game, identities):
    """Record dated official roster listings, not inferred appearances or transactions."""
    gid = str(game["game_id"])
    day = game["date"]
    for pid, row in identities.items():
        team, position = row.get("team"), row.get("positionCode")
        if not team or position not in {"C", "L", "R", "D", "G", "F", "LW", "RW"}:
            continue
        key = (team, position)
        entries = history.setdefault(str(pid), {})
        entry = entries.setdefault(key, {"team": team, "position": position, "games": {}})
        entry["games"][gid] = day


def finalize_roster_history(history):
    """Compact exact game/date receipts without claiming uninterrupted tenure."""
    result = {}
    for pid, entries in sorted(history.items()):
        rows = []
        for (team, position), entry in sorted(entries.items()):
            games = sorted(entry["games"].items(), key=lambda x: (x[1], x[0]))
            if not games:
                continue
            first, last = games[0], games[-1]
            rows.append({
                "team": team, "position": position,
                "first_observed_date": first[1], "last_observed_date": last[1],
                "roster_listings": len(games),
                "game_ids": [g for g, _ in games],
                "first_source": f"{API}/gamecenter/{first[0]}/play-by-play",
                "source": f"{API}/gamecenter/{last[0]}/play-by-play",
                "evidence_kind": "official_game_roster_listing",
            })
        if rows:
            result[pid] = sorted(rows, key=lambda x: (x["first_observed_date"], x["team"], x["position"]))
    return result


def extract_game_usage(box, game, captured):
    """Exact completed-game boxscore observations, never projected lines or roles."""
    gid = str(game["game_id"])
    if str(box.get("id")) != gid or box.get("gameDate") != game["date"] or box.get("gameState") not in {"FINAL", "OFF"}:
        raise ValueError(f"Boxscore identity/finality mismatch for {gid}")
    stats = box.get("playerByGameStats") or {}
    result = {}
    for side, key in (("away", "awayTeam"), ("home", "homeTeam")):
        team = game[f"{side}_team"]
        if (box.get(key) or {}).get("abbrev") != team:
            raise ValueError(f"Boxscore team mismatch for {gid}")
        groups = stats.get(key) or {}
        for group in ("forwards", "defense", "goalies"):
            for player in groups.get(group) or []:
                pid = str(player.get("playerId") or "")
                if not pid.isdecimal():
                    continue
                row = {
                    "game_id": gid, "date": game["date"], "team": team,
                    "position": player.get("position"), "home_away": side,
                    "time_on_ice": player.get("toi"), "observed_at": captured,
                    "source": f"{API}/gamecenter/{gid}/boxscore",
                    "evidence_kind": "official_completed_game_boxscore",
                }
                if group == "goalies":
                    if isinstance(player.get("starter"), bool):
                        row["starter"] = player["starter"]
                    row["role"] = "goalie"
                else:
                    if type(player.get("shifts")) is int:
                        row["shifts"] = player["shifts"]
                    row["role"] = "skater"
                if pid in result:
                    raise ValueError(f"Duplicate boxscore player {pid} in {gid}")
                result[pid] = row
    if not result:
        raise ValueError(f"Empty boxscore player data for {gid}")
    return result


def collect_game_usage(games, captured, fetch=get):
    rows = defaultdict(list)
    failures = []
    def one(game):
        try:
            return game, extract_game_usage(fetch(f"/gamecenter/{game['game_id']}/boxscore"), game, captured), None
        except (OSError, ValueError, KeyError, TypeError) as exc:
            return game, {}, str(exc)
    with ThreadPoolExecutor(max_workers=12) as pool:
        for game, data, error in pool.map(one, games):
            if error:
                failures.append({"game_id": game["game_id"], "reason": error})
            for pid, observation in data.items():
                rows[pid].append(observation)
    for observations in rows.values():
        observations.sort(key=lambda row: (row["date"], row["game_id"]), reverse=True)
    return dict(rows), {"games_requested": len(games), "games_collected": len(games) - len(failures), "failures": failures}


def collect(season, today=None, fetch=get):
    today = today or datetime.now(ZoneInfo("America/New_York")).date()
    start = date(int(season[:4]), 9, 15)
    captured = datetime.now(timezone.utc).isoformat()
    weeks = [(start+timedelta(days=i)).isoformat() for i in range(0,(today-start).days+1,7)]
    games, teams = {}, set()
    with ThreadPoolExecutor(max_workers=12) as pool:
        for schedule in pool.map(fetch, ["/schedule/" + week for week in weeks]):
            for day in schedule["gameWeek"]:
                if date.fromisoformat(day["date"]) > today:
                    continue
                for g in day["games"]:
                    if str(g["season"]) != season or g["gameType"] != 2:
                        continue
                    teams.update(g[key]["abbrev"] for key in ("homeTeam","awayTeam"))
                    if g["gameState"] in {"FINAL","OFF"}:
                        games[g["id"]] = {"game_id": str(g["id"]), "date": day["date"],
                                          "home_team": g["homeTeam"]["abbrev"], "away_team": g["awayTeam"]["abbrev"]}
        if not games:
            raise ValueError("No completed NHL regular-season games found for ledger")
        hands, players = {}, {}
        for team, roster in zip(sorted(teams), pool.map(fetch, [f"/roster/{t}/{season}" for t in sorted(teams)])):
            for group in roster.values():
                for p in group:
                    pid = str(p["id"])
                    if p.get("shootsCatches") in {"L","R"}:
                        hands[pid] = (p["shootsCatches"], f"{API}/roster/{team}/{season}")
                    players[pid] = {**p, "team": team}
        rows = []
        roster_history = {}
        for payload in pool.map(fetch, [f"/gamecenter/{gid}/play-by-play" for gid in sorted(games)]):
            events, identities = extract(payload,captured)
            record_roster_history(roster_history, games[payload['id']], identities)
            rows.extend(events)
            for pid, p in identities.items():
                players.setdefault(pid,p)
    missing = sorted(({row["shooterId"] for row in rows} | {pid for pid, p in players.items() if p.get("positionCode") not in (None,"G")}) - hands.keys())
    def recover_hand(pid):
        path = f"/player/{pid}/landing"
        try:
            hand = fetch(path).get("shootsCatches")
        except (OSError, ValueError):
            return pid, None
        return pid, (hand, API + path) if hand in {"L","R"} else None
    with ThreadPoolExecutor(max_workers=8) as pool:
        hands.update({pid: hand for pid, hand in pool.map(recover_hand, missing) if hand})
    by_scorer, by_goalie = defaultdict(list), defaultdict(list)
    for row in rows:
        hand = hands.get(row["shooterId"])
        if hand:
            row["shooterHandedness"], row["shooterHandednessSource"] = hand
        by_scorer[row["shooterId"]].append(row)
        if row["goalieId"]:
            by_goalie[row["goalieId"]].append(row)
    game_usage, game_usage_coverage = collect_game_usage(list(games.values()), captured, fetch)
    return {"game_usage": game_usage, "game_usage_coverage": game_usage_coverage,
            "skaters": by_scorer, "goalies": by_goalie, "players": players, "hands": hands, "games": list(games.values()),
            "roster_history": finalize_roster_history(roster_history),
            "coverage": {"season":season, "observed_at":captured, "final_games_reconciled":len(games),
                         "credited_goals":len(rows), "empty_net_goals":sum(r["emptyNet"] for r in rows),
                         "goals_with_unknown_handedness":sum(not r.get("shooterHandedness") for r in rows)}}


def summarize(rows):
    pockets = Counter()
    for r in rows:
        h,p=r.get("shooterHandedness"),r.get("shooterPosition")
        key = h + ("-shot defense" if p == "D" else "-shot forward") if h in {"L","R"} and p in {"C","L","R","F","D","LW","RW"} else "Unclassified"
        pockets[key] += 1
    return {"shot_types":dict(Counter(r.get("officialShotType") or "Not recorded" for r in rows)),
            "hand_position":dict(pockets)}
