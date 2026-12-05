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


def derive_projected_route_inputs(ledger, roster):
    """Project historical scorer/assist roles only onto a sourced current line unit.

    This is candidate evidence, not confirmation of tonight's finisher. A route
    exists only when an official credited goal has a dated recap annotation and
    the scorer is independently joined to a current projected unit.
    """
    slate_day=ledger["slate"]["date"]
    as_of=instant(ledger["as_of"])
    games={str(g["game_id"]):g for g in ledger["games"] if not g.get("schedule_only")}
    current={}
    for row in roster:
        gid=str(row.get("game_id") or "")
        pid=str(row.get("player_id") or "")
        if gid and pid and row.get("projected_unit"):
            current.setdefault((gid,pid),[]).append(row)
    opportunities=[]
    deployments=[]
    deployment_keys=set()
    opportunity_keys=set()

    def add_role(gid, team, unit, player_id, role, source, published_at, goal_ref, role_source):
        key=(gid,team,unit,str(player_id),role)
        if key in deployment_keys:
            return
        deployment_keys.add(key)
        deployments.append({
            "game_id":gid,"team":team,"unit":unit,"player_id":str(player_id),
            "role":role,"date":slate_day,"mode":"projected","confirmed":False,
            "source":source,"published_at":published_at,
            "role_projection_method":"HISTORICAL_CREDITED_GOAL_CHAIN_JOINED_TO_DATED_PROJECTED_LINE_UNIT",
            "role_evidence_source":role_source,"role_evidence_goal":goal_ref,
            "not_current_role_confirmation":True,
        })

    for goal in ledger.get("historicalOfficialPbpEvents",[]):
        if (goal.get("type")!="goal" or goal.get("credited") is not True
                or goal.get("emptyNet") is True
                or not goal.get("finishingAction") or not goal.get("goalieTarget")):
            continue
        scorer_id=str(goal.get("shooterId") or "")
        if not scorer_id:
            continue
        annotation_source=goal.get("annotation_source") or goal.get("source")
        annotation_at=goal.get("published_at")
        if not annotation_source or not annotation_at:
            continue
        goal_ref={"gameId":str(goal.get("gameId")),"eventId":str(goal.get("eventId")),
                  "date":goal.get("date"),"scorerId":scorer_id}
        for (gid,pid),scorer_rows in current.items():
            if pid!=scorer_id or gid not in games:
                continue
            game=games[gid]
            start=instant(game["start_utc"])
            for scorer in scorer_rows:
                team=str(scorer["team"])
                unit=str(scorer["projected_unit"])
                unit_source=scorer.get("unit_source") or scorer.get("source")
                unit_at=scorer.get("published_at")
                if not unit_source or not unit_at:
                    continue
                published=max(instant(annotation_at),instant(unit_at))
                if published>=start or published>as_of:
                    continue
                add_role(gid,team,unit,pid,"finisher",unit_source,unit_at,goal_ref,annotation_source)
                setup_ids=[]
                for assist_id in (goal.get("assist1PlayerId"),goal.get("assist2PlayerId")):
                    if not assist_id:
                        continue
                    for assist in current.get((gid,str(assist_id)),[]):
                        if str(assist.get("team"))==team and str(assist.get("projected_unit"))==unit:
                            add_role(gid,team,unit,assist_id,"setup",
                                     assist.get("unit_source") or assist.get("source"),
                                     assist.get("published_at"),goal_ref,annotation_source)
                            setup_ids.append(str(assist_id))
                key=(gid,team,pid,goal_ref["gameId"],goal_ref["eventId"],unit)
                if key in opportunity_keys:
                    continue
                opportunity_keys.add(key)
                opportunities.append({
                    "game_id":gid,"team":team,"unit":unit,
                    "start_utc":game["start_utc"],"date":slate_day,
                    "mode":"projected","confirmed":False,
                    "finishing_role":"finisher","action":goal["finishingAction"],
                    "goalie_target":goal["goalieTarget"],
                    "shooting_orientation":scorer.get("shoots"),
                    "creation":goal.get("delivery"),
                    "opportunity_origin":goal.get("opportunityOrigin"),
                    "defensive_breakdown":goal.get("defensiveBreakdown"),
                    "source":annotation_source,"published_at":published.isoformat(),
                    "deployment_source":unit_source,
                    "historical_goal_reference":goal_ref,
                    "historical_goalie_id":str(goal.get("goalieId") or ""),
                    "setup_role":"setup" if setup_ids else None,
                    "setup_player_ids":sorted(set(setup_ids)),
                    "role_projection_method":"HISTORICAL_CREDITED_GOAL_CHAIN_JOINED_TO_DATED_PROJECTED_LINE_UNIT",
                    "not_current_role_confirmation":True,
                })
    return opportunities,deployments


def execute(capture, evidence, mode):
    ledger, roster = build_ledger(capture, evidence, mode)
    derived_opportunities, derived_deployments = ([], [])
    if mode == "projected":
        derived_opportunities, derived_deployments = derive_projected_route_inputs(ledger, roster)
        ledger["opportunities"].extend(derived_opportunities)
        ledger["deployments"].extend(derived_deployments)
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
        "lookback_days": capture.get("lookback_days"),
        "eligible_projected_skater_rows": len(roster),
        "players_with_projected_unit": sum(1 for p in roster if p.get("projected_unit")),
        "opportunity_records": len(ledger["opportunities"]),
        "derived_opportunity_records": len(derived_opportunities),
        "deployment_role_records": len(ledger["deployments"]),
        "derived_deployment_role_records": len(derived_deployments),
        "route_input_status": (
            "SOURCE_BACKED_PROJECTED_ROUTES_AVAILABLE" if ledger["opportunities"] and ledger["deployments"]
            else "NO_SOURCE_BACKED_CURRENT_FINISHING_ROUTE_INPUTS"
        ),
    }
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("slate_date")
    parser.add_argument("--mode", type=str.lower, choices=["projected", "confirmed"], default="projected")
    parser.add_argument("--lookback", type=int, default=14)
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

