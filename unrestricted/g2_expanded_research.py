"""Expand G2 research for every unresolved player, never just the favorites."""
from pathlib import Path
import json
from datetime import datetime
from .g2_archetype import classify
from .g2_player_research import collect_player_goals
from .nhl_recap_evidence import collect_annotations

FIELDS = ("providerOriginZone","providerOriginSource","providerOriginRecordId","providerOriginApproximate","shooterArchetype","shooterArchetypeSource","edgeArea","edgeAreaSource",
          "finishingAction","goalieTarget","opportunityOrigin","delivery")
def key(e):
    return str(e["gameId"]),str(e["eventId"])

def reuse_scouting(capture, path, roster):
    """Reuse tags only for matching official credited events, never fabricated goals."""
    path = Path(path)
    if not path.exists():
        return 0
    try:
        data = json.loads(path.read_text())
        if data["date"] >= capture["date"]:
            return 0
        if datetime.fromisoformat(data["as_of"].replace("Z","+00:00")) > datetime.fromisoformat(capture["observed_at"].replace("Z","+00:00")):
            return 0
    except (ValueError, OSError, KeyError, TypeError):
        return 0
    raw = {key(e):e for e in capture["historicalOfficialPbpEvents"]}
    annotations = {key(e):e for e in capture["historical_goal_annotations"]}
    reused = 0
    for pid in {str(p["player_id"]) for p in roster}:
        for e in data.get("skaters",{}).get(pid,{}).get("goals",[]):
            actual = raw.get(key(e))
            if not actual or str(actual["shooterId"]) != pid or str(actual["goalieId"]) != str(e.get("goalieId")) or actual["date"] != e.get("date"):
                continue
            if not e.get("source") or not e.get("published_at"):
                continue
            row = annotations.get(key(e))
            if row is None:
                row = {k:e[k] for k in ("gameId","eventId","date","shooterId","goalieId","source","published_at")}
                annotations[key(e)] = row
            changed = False
            for field, source_field in (("shooterArchetype","shooterArchetypeSource"),("edgeArea","edgeAreaSource")):
                if not row.get(field) and e.get(field) and e.get(source_field):
                    row[field],row[source_field] = e[field],e[source_field]
                    changed = True
            reused += changed
    capture["historical_goal_annotations"] = list(annotations.values())
    return reused

def expand(capture, roster, lanes, *, collect=collect_player_goals, annotate=collect_annotations, reuse_path=None, allow_prior_season=True):
    def profiles():
        tags = {key(e):e for e in capture["historical_goal_annotations"]}
        by = {}
        for e in capture["historicalOfficialPbpEvents"]:
            if e.get("emptyNet") or not e.get("credited") or e["date"] >= capture["date"]:
                continue
            row = dict(e)
            row.update({k:v for k,v in tags.get(key(e),{}).items() if k in FIELDS})
            by.setdefault(str(e["shooterId"]),[]).append(row)
        return {str(p["player_id"]):classify(by.get(str(p["player_id"]),[]),lanes.get(str(p["game_id"]))) for p in roster}
    reused = reuse_scouting(capture,reuse_path,roster) if reuse_path else 0
    before = profiles()
    remaining = [p for p in roster if before[str(p["player_id"])]["decision"] != "PASS"]
    coverage = {"reused_events":reused,"initial_unresolved":sorted({str(p["player_id"]) for p in remaining}),"passes":[]}
    if remaining and allow_prior_season:
        goals, games, receipts = collect(remaining,capture["historicalOfficialPbpEvents"],capture["date"],season_offset=1)
        capture["historicalOfficialPbpEvents"].extend(goals)
        if games:
            annotations, errors = annotate(games,goals)
            capture["historical_goal_annotations"].extend(annotations)
            capture.setdefault("recap_errors",[]).extend(errors)
        if reuse_path:
            coverage["reused_events"] += reuse_scouting(capture,reuse_path,remaining)
        coverage["passes"].append(receipts)
    after = profiles()
    coverage["evaluated_ids"] = sorted(after)
    coverage["unresolved_ids"] = sorted(pid for pid,p in after.items() if p["decision"] != "PASS")
    coverage["resolved_ids"] = sorted(pid for pid,p in after.items() if p["decision"] == "PASS")
    return coverage
