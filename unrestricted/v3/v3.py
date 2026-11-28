"""Three-gate orchestration for qualitative, source-grounded paper testing.

A reasoner implements scoring_environment(game), individual_identification(game,
environment), and core_selection(survivors, size). No numeric ranking or legacy
engine is called. The reasoner is responsible for actual comparative research.
"""
from copy import deepcopy
from datetime import datetime

def _time(s):
    t = datetime.fromisoformat(s.replace("Z", "+00:00"))
    if t.utcoffset() is None:
        raise ValueError("Use offset-aware timestamps")
    return t

def run(games, reasoner, as_of, size=3):
    cutoff = _time(as_of)
    games = deepcopy(list(games))
    ids = [str(g["game_id"]) for g in games]
    if len(ids) != len(set(ids)):
        raise ValueError("Duplicate matchup identity")
    audit = {"version": "unrestricted-v3", "mode": "paper",
             "as_of": as_of, "G0": [], "G1": [], "G2": None,
             "omissions": [], "core": []}
    environments = []
    for g in games:
        gid = str(g["game_id"])
        if cutoff >= _time(g["start_utc"]):
            audit["omissions"].append({"game_id": gid, "reason": "puck drop freeze"})
            continue
        clean = dict(g)
        # Only dated, attributable pre-puck evidence enters reasoning.
        clean["evidence"] = [
            e for e in g.get("evidence", [])
            if e.get("source") and e.get("published_at")
            and _time(e["published_at"]) <= cutoff
            and _time(e["published_at"]) < _time(g["start_utc"])
        ]
        # Input schema: game identity, start, eligible players, and dated evidence.
        clean = {k: clean[k] for k in ("game_id", "start_utc", "eligible_players", "evidence")}
        environment = reasoner.scoring_environment(deepcopy(clean))
        audit["G0"].append({"game_id": gid, "finding": deepcopy(environment)})
        environments.append((clean, environment))
    survivors = []
    for g, environment in environments:
        gid = str(g["game_id"])
        result = reasoner.individual_identification(deepcopy(g), deepcopy(environment))
        audit["G1"].append({"game_id": gid, "finding": deepcopy(result)})
        if not result or result.get("player_id") is None:
            audit["omissions"].append({"game_id": gid, "reason": "no individual decision supplied"})
            continue
        eligible = {str(p["player_id"]) for p in g["eligible_players"]}
        if str(result["player_id"]) not in eligible:
            raise ValueError("G1 selected an ineligible player")
        survivors.append(dict(deepcopy(result), game_id=gid))
    if survivors:
        decision = reasoner.core_selection(deepcopy(survivors), size)
        audit["G2"] = deepcopy(decision)
        selected = [str(i) for i in decision["game_ids"]]
        by_game = {s["game_id"]: s for s in survivors}
        if len(selected) != len(set(selected)) or any(i not in by_game for i in selected):
            raise ValueError("G2 must select distinct G1 survivors")
        if len(selected) > size:
            raise ValueError("G2 exceeded requested Core size")
        audit["core"] = [deepcopy(by_game[i]) for i in selected]
    audit["requested_size"] = size
    audit["complete"] = len(audit["core"]) == size
    return audit

def grade(card, scorer_ids_by_game):
    """Grade a separately frozen card; incomplete cards never count as wins."""
    hits = sum(str(p["player_id"]) in {str(i) for i in scorer_ids_by_game.get(p["game_id"], [])}
               for p in card["core"])
    return {"hits": hits, "required": card["requested_size"],
            "grade": "WIN" if card["complete"] and hits == card["requested_size"] else "LOSS"}
