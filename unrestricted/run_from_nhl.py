"""Join a dated NHL collection to independent pregame evidence, then run G0–G10.

The source file documents observations, not selections. Neither this command
nor the evidence file can designate a Core. The selection runner alone does.
"""
from __future__ import annotations

import argparse
from datetime import datetime
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

if __package__:
    from .nhl_official_inputs import NHL, collect, utc_now
    from .nhl_projected_lineups import projected_games
else:
    from nhl_official_inputs import NHL, collect, utc_now
    from nhl_projected_lineups import projected_games

ANNOTATIONS = {
    "finishingAction", "goalieTarget", "opportunityOrigin", "defensiveBreakdown", "delivery",
}


def instant(value):
    if not isinstance(value, str):
        raise ValueError("missing observation timestamp")
    result = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if result.tzinfo is None:
        raise ValueError("observation timestamp has no timezone")
    return result


def usable(row, as_of):
    return bool(row.get("source") and instant(row.get("published_at")) <= as_of)


def build_ledger(capture, evidence, mode):
    as_of = instant(capture["observed_at"])
    slate_day = capture["date"]
    if evidence and (evidence.get("date") != slate_day or evidence.get("mode") != mode):
        raise ValueError("evidence snapshot slate date/stage does not match the requested run")
    games_by_id = {str(g["game_id"]): g for g in capture["official_schedule"]}
    supported_games = {}
    for row in evidence.get("games", []):
        game_id = str(row["game_id"])
        if game_id in supported_games or game_id not in games_by_id:
            raise ValueError("unknown or duplicate pregame game ID")
        official = games_by_id[game_id]
        for key in ("date", "home_team", "away_team", "start_utc"):
            if row.get(key) != official[key]:
                raise ValueError(f"pregame {key} disagrees with official schedule for {game_id}")
        # The runner additionally enforces stage/cutoff and complete skater census.
        if row.get("mode") != mode or not usable(row, as_of):
            raise ValueError(f"pregame game evidence is unsourced, future-dated or wrong-stage: {game_id}")
        supported_games[game_id] = row

    annotations_by_key = {}
    raw_goals = {(str(x["gameId"]), str(x["eventId"])): x
                 for x in capture.get("historicalOfficialPbpEvents", [])}
    external = evidence.get("historical_goal_annotations", [])
    external_ids = {(str(r["gameId"]), str(r["eventId"])) for r in external}
    automatic = [r for r in capture.get("historical_goal_annotations", [])
                 if (str(r["gameId"]), str(r["eventId"])) not in external_ids]
    for row in [*automatic, *external]:
        k = str(row["gameId"]), str(row["eventId"])
        goal = raw_goals.get(k)
        if k in annotations_by_key or goal is None:
            raise ValueError(f"annotation lacks unique credited NHL event: {k}")
        if (str(row.get("shooterId")) != str(goal["shooterId"])
                or str(row.get("goalieId")) != str(goal["goalieId"])
                or row.get("date") != goal["date"]):
            raise ValueError(f"annotation disagrees with credited scorer, goalie or date: {k}")
        if not usable(row, as_of):
            raise ValueError(f"annotation unsourced or future-dated: {k}")
        annotations_by_key[k] = row
    goals = []
    for k, raw in raw_goals.items():
        goal = {**raw, "published_at": raw["observed_at"]}
        annotation = annotations_by_key.get(k)
        if annotation:
            goal.update({k2: annotation[k2] for k2 in ANNOTATIONS if k2 in annotation})
            goal["annotation_source"] = annotation["source"]
            goal["official_source"] = raw["source"]
            goal["source"] = annotation["source"]
            # Use the latest time when BOTH inputs were available to this runner.
            goal["published_at"] = max((raw["observed_at"], annotation["published_at"]), key=instant)
        goals.append(goal)
    ledger = {
        "as_of": capture["observed_at"], "mode": mode,
        "slate": {"game_ids": list(games_by_id), "date": slate_day,
                  "source": f"{NHL}/score/{slate_day}", "published_at": capture["observed_at"]},
        "games": [supported_games.get(k, dict(v, mode=mode, published_at=v["observed_at"],
                                             schedule_only=True))
                  for k, v in games_by_id.items()], "historicalOfficialPbpEvents": goals,
        "opportunities": evidence.get("opportunities", []), "deployments": evidence.get("deployments", []),
    }
    return ledger, evidence.get("roster", [])


def execute(capture, evidence, mode):
    ledger, roster = build_ledger(capture, evidence, mode)
    runner = Path(__file__).with_name("run_g0_g10.py")
    with TemporaryDirectory(prefix="blender-inputs-") as tmp:
        path = Path(tmp)
        ledger_path, roster_path = path / "ledger.json", path / "roster.json"
        ledger_path.write_text(json.dumps(ledger), encoding="utf-8")
        roster_path.write_text(json.dumps(roster), encoding="utf-8")
        completed = subprocess.run(
            [sys.executable, str(runner), str(ledger_path), str(roster_path), capture["date"]],
            capture_output=True, text=True, check=True,
        )
        result = json.loads(completed.stdout)
    canonical = json.dumps([ledger, roster], sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    fingerprint = sha256(canonical.encode("utf-8")).hexdigest()
    result["engine"] = "unrestricted-g0-g10"
    result["run_id"] = f'{capture["date"]}.{mode}.{fingerprint[:24]}'
    result["input_sha256"] = fingerprint
    result["official_input_capture"] = {
        "observed_at": capture["observed_at"], "scheduled_game_ids": capture["scheduled_game_ids"],
        "credited_goal_count": len(capture["historicalOfficialPbpEvents"]),
        "annotated_goal_count": sum(1 for g in ledger["historicalOfficialPbpEvents"] if g.get("annotation_source")),
        "recap_errors": capture.get("recap_errors", []),
        "projected_lineup_errors": capture.get("projected_lineup_errors", []),
        "sourced_game_lineups": sum(not g.get("schedule_only") for g in ledger["games"]),
        "collection_errors": capture["collection_errors"],
        "source_limitations": capture["missing_from_source"],
    }
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("slate_date")
    parser.add_argument("--mode", type=str.lower, choices=["projected", "confirmed"], default="projected")
    parser.add_argument("--lookback", type=int, default=1)
    parser.add_argument("--evidence", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    capture = collect(args.slate_date, args.lookback, recaps=True)
    evidence = json.loads(args.evidence.read_text(encoding="utf-8")) if args.evidence else {}
    if args.mode == "projected" and not args.evidence:
        games, roster, issues = projected_games(capture)
        capture["projected_lineup_errors"] = issues
        capture["observed_at"] = utc_now()
        evidence = {"date":args.slate_date,"mode":args.mode,"games":games,"roster":roster}
    result = execute(capture, evidence, args.mode)
    encoded = json.dumps(result, indent=2) + "\n"
    if args.output:
        with args.output.open("x", encoding="utf-8") as f:
            f.write(encoded)
    else:
        sys.stdout.write(encoded)


if __name__ == "__main__":
    main()

