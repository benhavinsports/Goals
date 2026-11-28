"""V3 live evidence adapter; historical replays require archived pregame packets."""
from datetime import datetime, timezone
from zoneinfo import ZoneInfo
import requests
from nhl_data import get_schedule, get_history, events, roster
from deployment_sources import fetch_deployment, norm_name

def collect(day, now=None):
    now = now or datetime.now(timezone.utc)
    if day != now.astimezone(ZoneInfo("America/New_York")).date().isoformat():
        raise ValueError("Historical runs require archived pregame evidence, not current lineups")
    games = []
    goalie_url = "https://www.dailyfaceoff.com/starting-goalies/" + day
    try:
        from nhl_true_blender_engine.dfo_dated_starters import parse_dfo_starters
        reply = requests.get(goalie_url, headers={"User-Agent":"Mozilla/5.0"}, timeout=20)
        reply.raise_for_status()
        goalie_html = reply.text
        goalie_error = None
    except Exception as exc:
        goalie_html = None
        goalie_error = str(exc)
    for g in get_schedule(day):
        start = datetime.fromisoformat(g["startTimeUTC"].replace("Z","+00:00"))
        if start <= now: continue
        packet = {"game_id": str(g["gameId"]), "start_utc": g["startTimeUTC"],
                  "eligible_players": [], "evidence": []}
        def add(source, kind, payload):
            stamp = datetime.now(timezone.utc)
            if stamp < start:
                packet["evidence"].append({"source":source,"published_at":stamp.isoformat(),
                    "timestamp_kind":"observed live pregame snapshot; not original publication time",
                    "kind":kind,"payload":payload})
        add("https://api-web.nhle.com/v1/schedule/"+day,"matchup",
            {k:g.get(k) for k in ("homeAbbrev","awayAbbrev","homeTeamId","awayTeamId")})
        goalie_game = {"id":g["gameId"],"away":g["awayAbbrev"],"home":g["homeAbbrev"],
                       "startUTC":g["startTimeUTC"],"rosters":{}}
        for side in ("away","home"):
            team=g[side+"Abbrev"]
            roster_url=f"https://api-web.nhle.com/v1/roster/{team}/current"
            try:
                official=roster(None,None,side,team)
                add(roster_url,"official_roster_context",{"team":team,"players":official})
                goalie_game["rosters"][team]={"data":{"goalies":[
                    {"id":p["playerId"],"name":p["name"]} for p in official if p["section"]=="goalies"]}}
                by_name={norm_name(p["name"]):p for p in official if p["section"]!="goalies"}
                rows,meta=fetch_deployment(team,g.get(side+"Name"),slate_date=day)
                matched=set()
                for row in rows:
                    p=by_name.get(norm_name(row.get("playerName")))
                    if p and p["playerId"] not in matched:
                        matched.add(p["playerId"])
                        packet["eligible_players"].append({"player_id":str(p["playerId"]),
                            "name":p["name"],"team":team,"status":"projected",
                            "position":p.get("position"),"deployment":row})
                for attempt in meta.get("attempts",[]):
                    url=attempt.get("url")
                    if isinstance(url,str) and url.startswith("https://"):
                        add(url,"deployment_source_receipt",{"team":team,"attempt":attempt})
                add(roster_url,"roster_join_audit",{"team":team,
                    "unmatched_projected_names":[r.get("playerName") for r in rows
                        if norm_name(r.get("playerName")) not in by_name],
                    "roster_not_in_projection":[p["name"] for p in by_name.values()
                        if p["playerId"] not in matched],
                    "deployment_status":meta.get("status")})
            except Exception as e:
                add(roster_url,"collection_error",str(e))
            try:
                bundles,errors=get_history(team,day,limit=3)
                for b in bundles:
                    gid=b["game"]["gameId"]
                    add(f"https://api-web.nhle.com/v1/gamecenter/{gid}/play-by-play",
                        "historical_goal_context",{"team":team,"date":b["game"]["gameDate"],
                        "goals":[e for e in events(b["plays"]) if e["type"]=="goal"],
                        "roster_spots":b["plays"].get("rosterSpots",[])})
                if errors: add("https://api-web.nhle.com/v1/","history_collection_errors",errors)
            except Exception as e:
                add("https://api-web.nhle.com/v1/","collection_error",str(e))
        if goalie_html is not None:
            try:
                diagnostics=[]
                matches,status=parse_dfo_starters(goalie_html,day,[goalie_game],diagnostics)
                add(goalie_url,"starting_goalies",{"matches":matches,"status":status,"diagnostics":diagnostics})
            except Exception as e:
                add(goalie_url,"collection_error",str(e))
        else:
            add(goalie_url,"collection_error",goalie_error)
        games.append(packet)
    return games
