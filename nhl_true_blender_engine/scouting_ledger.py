"""Build a reusable player-indexed scouting ledger from validated native evidence.
Never turn missing observations into a weakness or archetype."""
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
import json

def stamp(value):
    return datetime.fromisoformat(value.replace("Z","+00:00"))

def build(ledger, roster):
    asof=stamp(ledger["as_of"])
    day=ledger["slate"]["date"]
    players={}
    goalies={}
    def player(pid):
        return players.setdefault(str(pid),{"hands":[],"goals":[]})
    def goalie(pid):
        return goalies.setdefault(str(pid),{"concessions":[]})
    def valid(source, at):
        try: return bool(source) and stamp(at)<=asof
        except (ValueError, TypeError, AttributeError): return False
    for r in roster:
        if not r.get("player_id"): continue
        p=player(r["player_id"])
        p["name"]=r.get("player")
        h=r.get("shoots")
        if h in ("L","R") and valid(r.get("shoots_source"),r.get("shoots_published_at")):
            p["hands"].append({"hand":h,"source":r["shoots_source"],"published_at":r["shoots_published_at"]})
    seen=set()
    for e in ledger.get("historicalOfficialPbpEvents",[]):
        key=(str(e.get("gameId") or ""),str(e.get("eventId") or ""))
        if not all(key) or key in seen or not e.get("credited") or e.get("emptyNet") is not False or not e.get("shooterId") or not e.get("goalieId") or not e.get("date") or e["date"]>=day or not valid(e.get("source"),e.get("published_at")): continue
        seen.add(key)
        row={k:e[k] for k in ("gameId","eventId","date","source","published_at","shooterId","goalieId","officialShotType","shot_origin_xy","finishingAction","goalieTarget","opportunityOrigin","delivery","edgeArea","edgeAreaSource","shooterArchetype","shooterArchetypeSource","shooterHandedness","shooterHandednessSource","shooterHandednessPublishedAt") if k in e}
        p=player(e["shooterId"])
        p["goals"].append(row)
        goalie(e["goalieId"])["concessions"].append(row)
        h=e.get("shooterHandedness")
        if h in ("L","R") and valid(e.get("shooterHandednessSource"),e.get("shooterHandednessPublishedAt")):
            hand={"hand":h,"source":e["shooterHandednessSource"],"published_at":e["shooterHandednessPublishedAt"]}
            if hand not in p["hands"]: p["hands"].append(hand)
    for pid,r in ledger.get("goalie_edge_profiles",{}).items():
        if valid(r.get("source"),r.get("published_at")): goalie(pid)["edge"]=r
    for p in players.values():
        p["documented_archetypes"] = dict(Counter(e["shooterArchetype"] for e in p["goals"] if e.get("shooterArchetype") and e.get("shooterArchetypeSource") and e.get("edgeArea") and e.get("edgeAreaSource")))
        p["finishing_actions"]=dict(Counter(e["finishingAction"] for e in p["goals"] if e.get("finishingAction")))
    for p in goalies.values():
        p["net_entry_concessions"]=dict(Counter(e["goalieTarget"] for e in p["concessions"] if e.get("goalieTarget")))
    return {"schema_version":1,"as_of":ledger["as_of"],"date":day,"skaters":players,"goalies":goalies}

def save(ledger,roster,path):
    data=build(ledger,roster)
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(data,separators=(",",":")),encoding="utf-8")
    return {"skaters":len(data["skaters"]),"goalies":len(data["goalies"]),
            "documented_archetype_players":sum(bool(p["documented_archetypes"]) for p in data["skaters"].values()),
            "handedness_players":sum(bool(p["hands"]) for p in data["skaters"].values())}
