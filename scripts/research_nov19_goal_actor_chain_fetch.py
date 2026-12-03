"""Research-only NHL credited-goal actor source recovery for Nov19 replay.

Capture official first/second assists rather than treating season goals or
historical shot-location overlaps as evidence of a future recipient.
Source retrieval occurs AFTER the historical game: never label this a blind
pregame frozen result. No Blender gate decisions or saved cards are touched.
"""
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from collections import Counter
import gzip
import hashlib
import json
import time
import urllib.request

SLATE = "2026-11-19"
SEASON = "20262027"
TEAMS = "ANA BOS BUF CAR CBJ CGY CHI COL DAL DET EDM FLA LAK MIN MTL NJD NSH NYI NYR OTT PHI PIT SEA SJS STL TBL TOR UTA VAN VGK WPG WSH".split()
OUT = Path("research/nov19-goal-actor-sources")
OUT.mkdir(parents=True, exist_ok=True)


def fetch(uri):
    problem = None
    for attempt in range(4):
        try:
            req = urllib.request.Request(uri, headers={
                "User-Agent": "ResearchNhlVerifiedScorerChain/1.0",
                "Accept": "application/json"})
            with urllib.request.urlopen(req, timeout=32) as response:
                return json.load(response)
        except Exception as exc:
            problem = exc
            time.sleep(0.6*(attempt+1))
    raise RuntimeError(f"{uri} {type(problem).__name__}: {problem}")


def team_schedule(team):
    data = fetch(f"https://api-web.nhle.com/v1/club-schedule-season/{team}/{SEASON}")
    verified = []
    for row in data.get("games") or []:
        gid = str(row.get("id") or "")
        day = str(row.get("gameDate") or "")
        if (gid.startswith("202602") and len(gid) == 10
            and day and day < SLATE and row.get("gameState") in ("FINAL","OFF")):
            verified.append({"id":gid,"date":day,
                             "home":(row.get("homeTeam") or {}).get("abbrev"),
                             "away":(row.get("awayTeam") or {}).get("abbrev")})
    return verified


games = {}
failures = []
with ThreadPoolExecutor(max_workers=10) as pool:
    jobs = {pool.submit(team_schedule, team):team for team in TEAMS}
    for job in as_completed(jobs):
        try:
            for row in job.result():
                gid = row["id"]
                if gid in games and games[gid]!=row:
                    raise ValueError(f"Inconsistent league schedule game identity: {gid}")
                games[gid] = row
        except Exception as exc:
            failures.append({"scheduleTeam":jobs[job],"error":str(exc)[:300]})
if len(games)<300 or failures:
    raise RuntimeError(f"Incomplete original pre-slate schedule {len(games)} games; {failures[:5]}")
print(f"Official pre-Nov19 final games {len(games)}",flush=True)


def one_goal_game(row):
    gid = row["id"]
    uri = f"https://api-web.nhle.com/v1/gamecenter/{gid}/play-by-play"
    data = fetch(uri)
    if str(data.get("id"))!=gid or data.get("gameState") not in ("FINAL","OFF"):
        raise ValueError(f"Wrong game identity or nonfinal PBP: {gid}")
    events = []
    missing = []
    for index,pbp in enumerate(data.get("plays") or []):
        if pbp.get("typeDescKey")!="goal":
            continue
        if (pbp.get("periodDescriptor") or {}).get("periodType")=="SO":
            continue
        d = pbp.get("details") or {}
        event_id = str(pbp.get("eventId") if pbp.get("eventId") is not None else
                       pbp.get("sortOrder") if pbp.get("sortOrder") is not None else
                       f"play-index-{index}")
        scorer = d.get("scoringPlayerId")
        if not scorer:
            missing.append({"gameId":gid,"eventId":event_id,"reason":"NO_OFFICIAL_SCORER_ID"})
            continue
        a1 = d.get("assist1PlayerId")
        a2 = d.get("assist2PlayerId")
        credited = [str(x) for x in (a1,a2) if x is not None]
        if str(scorer) in credited or len(credited)!=len(set(credited)):
            missing.append({"gameId":gid,"eventId":event_id,"reason":"CONFLICTING_NHL_GOAL_ACTORS"})
            continue
        events.append({
            "gameId":gid,"date":row["date"],"eventId":event_id,
            "type":"goal","sourceType":"OFFICIAL_NHL_DATED_PBP_SHOT_MECHANISM",
            "shooterId":str(scorer),"scorerPlayerId":str(scorer),
            "assist1PlayerId":str(a1) if a1 is not None else None,
            "assist2PlayerId":str(a2) if a2 is not None else None,
            "goalieId":str(d["goalieInNetId"]) if d.get("goalieInNetId") else None,
            "shotType":d.get("shotType") or d.get("shotTypeDescKey")
                       or d.get("shotTypeDescription"),
            "situationCode":pbp.get("situationCode"),
            "period":(pbp.get("periodDescriptor") or {}).get("number"),
            "timeInPeriod":pbp.get("timeInPeriod"),
            "x":d.get("xCoord"),"y":d.get("yCoord"),
            "ownerTeamId":str(d["eventOwnerTeamId"]) if d.get("eventOwnerTeamId") is not None else None,
            "sourceUrl":uri,
            "noAssistIdNotProofOfNoSetup":True,
            "notProofOfFutureGoal":True})
    return events, missing


observed = []
with ThreadPoolExecutor(max_workers=14) as pool:
    jobs = {pool.submit(one_goal_game,row):row["id"] for row in games.values()}
    for job in as_completed(jobs):
        try:
            events,missing = job.result()
            observed.extend(events)
            failures.extend(missing)
        except Exception as exc:
            failures.append({"gameId":jobs[job],"reason":str(exc)[:300]})
if len(observed)<1000 or any("error" in r for r in failures):
    raise RuntimeError(f"Not enough official credited goals or network fetch failed: {len(observed)}; {failures[:6]}")
observed.sort(key=lambda e:(e["date"],e["gameId"],e["eventId"]))
unique = {(e["gameId"],e["eventId"]) for e in observed}
if len(unique)!=len(observed):
    raise RuntimeError("Official PBP game/event IDs are not unique")
retrieved = datetime.now(timezone.utc).isoformat()
record = {"slateDate":SLATE,"retrievedAt":retrieved,
          "retrospectiveNotOriginalPregameCapture":True,
          "sourceGameDatesStrictlyBeforeSlate":True,
          "officialHistoricalGameCount":len(games),
          "sourceIdentity":"OFFICIAL_NHL_GAMECENTER_FINAL_PBP",
          "historicalGoalActorEvents":observed,
          "unverifiedOfficialGoalActors":failures}
target = OUT/"nov19_retro_official_goal_actor_chains.json.gz"
with gzip.open(target,"wt",encoding="utf-8",compresslevel=6) as f:
    json.dump(record,f,separators=(",",":"))
stats = Counter("both" if e["assist1PlayerId"] and e["assist2PlayerId"] else
                "one" if e["assist1PlayerId"] or e["assist2PlayerId"] else "none"
                for e in observed)
audit={"sourceGameCount":len(games),"historicalOfficialGoals":len(observed),
       "assistsByGoal":dict(stats),
       "invalidGoalActorEvents":len(failures),
       "retrievedAt":retrieved,"mode":"RETROSPECTIVE_ONLY",
       "noFutureScorerKnownAtPregame":True,
       "sourceDataSha256":hashlib.sha256(target.read_bytes()).hexdigest()}
(OUT/"provenance.json").write_text(json.dumps(audit,indent=2)+"\n")
print(json.dumps(audit,indent=2),flush=True)
