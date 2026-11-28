"""V3 evidence adapter. No legacy selection logic. Live collection only;
historical replays require independently archived pregame packets."""
from datetime import datetime, timezone
from nhl_data import get_schedule, get_history, events
from deployment_sources import fetch_deployment

def collect(day, now=None):
    now = now or datetime.now(timezone.utc)
    if day != now.astimezone(__import__('zoneinfo').ZoneInfo('America/New_York')).date().isoformat():
        raise ValueError("Historical runs require archived pregame evidence, not current lineups")
    games = []
    for g in get_schedule(day):
        start = datetime.fromisoformat(g["startTimeUTC"].replace("Z","+00:00"))
        if start <= now: continue
        packet = {"game_id": str(g["gameId"]), "start_utc": g["startTimeUTC"],
                  "eligible_players": [], "evidence": []}
        def add(source, kind, payload):
            stamp = datetime.now(timezone.utc)
            if stamp < start:
                packet["evidence"].append({"source":source,"published_at":stamp.isoformat(),
                    "timestamp_kind":"retrieved live snapshot","kind":kind,"payload":payload})
        add("https://api-web.nhle.com/v1/schedule/"+day,"matchup",
            {k:g[k] for k in ("homeAbbrev","awayAbbrev","homeTeamId","awayTeamId")})
        for side in ("away","home"):
            team=g[side+"Abbrev"]
            try:
                rows,meta=fetch_deployment(team,g[side+"Name"],slate_date=day)
                for row in rows:
                    name=row.get("playerName")
                    if name and (row.get("line") is not None or row.get("defensePair") is not None):
                        packet["eligible_players"].append({"player_id":team+":"+name,
                            "name":name,"team":team,"status":"projected"})
                add("https://www.nhl.com/news/nhl-lineup-projections-2026-27-season",
                    "deployment_with_provider_provenance",{"team":team,"rows":rows,"meta":meta})
            except Exception as e:
                add("https://www.nhl.com/news/nhl-lineup-projections-2026-27-season","collection_error",str(e))
            try:
                bundles,errors=get_history(team,day,limit=3)
                for b in bundles:
                    gid=b["game"]["gameId"]
                    add(f"https://api-web.nhle.com/v1/gamecenter/{gid}/play-by-play",
                        "historical_goal_context",{"team":team,"date":b["game"]["gameDate"],
                        "goals":[e for e in events(b["plays"]) if e["type"]=="goal"]})
            except Exception as e:
                add("https://api-web.nhle.com/v1/","collection_error",str(e))
        games.append(packet)
    return games
