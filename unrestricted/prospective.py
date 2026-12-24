"""First published pregame decisions only. Never import this module from selection."""
from collections import Counter, defaultdict
from datetime import datetime
from functools import lru_cache
import json
from pathlib import Path
from zoneinfo import ZoneInfo

from .g9_approaches import LABELS
from .grade_issued import grade
from .nhl_official_inputs import official_json

ROOT = Path("unrestricted/validation")
CORE = "First full-slate Core"


def instant(value):
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def freeze(result, now, commit, source_run, root=ROOT):
    day = result["date"]
    target = root / (day + ".json")
    if (target.exists() or not result.get("pregame") or result.get("stage") != "projected"
            or day != now.astimezone(ZoneInfo("America/New_York")).date().isoformat()):
        return
    games = result["games"]
    capture = result["official_input_capture"]
    ids = set(map(str, capture["scheduled_game_ids"]))
    if (len(ids) < 2 or capture.get("frozen_game_ids") or len(games) != len(ids)
            or ids != {str(g["game_id"]) for g in games}):
        return
    start = min(instant(g["start_utc"]) for g in games)
    if not instant(result["as_of"]) <= now < start:
        return
    trace = result["gate_trace"]
    g9 = trace["G9"]["records"][0]
    five = g9.get("five_approaches", {})
    groups = five.get("groups", [])
    if (not g9.get("full_slate_coverage") or five.get("withheld")
            or [r["approach"] for r in groups] != list(LABELS)):
        return
    eligible = {(str(r["game_id"]), str(r["player_id"])) for r in
                trace["G8"]["records"] if r.get("advanced") is True}
    core = [[str(p["game_id"]), str(p["player_id"])] for p in result.get("core", [])]
    if core != g9["selected"] or (core and not result.get("certified")):
        return
    picks = {r["approach"]: r["vote"] for r in groups}
    picks[CORE] = core
    size = min(3, len(ids))
    for card in picks.values():
        if not card:
            continue
        if (len(card) != size or len({g for g, p in card}) != size
                or len({p for g, p in card}) != size or any(
                    g not in ids or (g, p) not in eligible for g, p in card)):
            return
    record = dict(date=day, locked_at=now.isoformat(), first_start=start.isoformat(),
                  as_of=result["as_of"], source_commit=commit, source_run=source_run,
                  run_id=result["run_id"], input_sha256=result["input_sha256"],
                  rules=five["rule_sha256"], implementation=five["implementation_sha256"],
                  size=size, decisions=picks)
    root.mkdir(parents=True, exist_ok=True)
    with target.open("x") as stream:
        json.dump(record, stream, sort_keys=True, indent=2)
        stream.write("\n")


def score(root=ROOT, fetch=official_json):
    cached = lru_cache(None)(fetch)
    totals = defaultdict(Counter)
    days = []
    for file in sorted(root.glob("????-??-??.json")):
        row = json.loads(file.read_text())
        if not instant(row["as_of"]) <= instant(row["locked_at"]) < instant(row["first_start"]):
            raise ValueError("Invalid pregame receipt " + file.name)
        grades = {}
        for method, legs in row["decisions"].items():
            key = (row["rules"], row["implementation"], row["size"], method)
            outcome = "NO_SELECTION"
            if legs:
                # Only the frozen decision enters this isolated scorer.
                card = dict(date=row["date"], run_id=row["run_id"], verified=True,
                            core=[dict(game_id=g, player_id=p) for g, p in legs])
                try:
                    result = grade(card, cached)
                except (OSError, ValueError, TypeError, KeyError, AttributeError):
                    result = None
                outcome = result["result"] if result else "UNGRADED"
            totals[key][outcome] += 1
            grades[method] = outcome
        days.append(dict(date=row["date"], source_run=row["source_run"], grades=grades))
    return dict(days=days, totals=[dict(rules=k[0], implementation=k[1], size=k[2],
                method=k[3], counts=dict(v)) for k, v in sorted(totals.items())])


if __name__ == "__main__":
    Path("site/data/unrestricted-validation.json").write_text(json.dumps(score(), indent=2)+"\n")
