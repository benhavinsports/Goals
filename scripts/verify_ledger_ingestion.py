"""Check evidence delivery from source snapshots to the public Ledger, without selecting a Core."""
import argparse
from collections import Counter
import json
from pathlib import Path

CONTEXT_FIELDS = {"skaters": ("lineup_observations", "deployment_observations"),
                  "goalies": ("goalie_start_observations",)}


def verify_context(ledger, context):
    counts = Counter()
    for role, fields in CONTEXT_FIELDS.items():
        for pid, archive_card in context.get(role, {}).items():
            live = ledger[role].get(pid)
            for field in fields:
                archived = archive_card.get(field, [])
                retained = (live or {}).get(field, [])
                if retained != archived:
                    raise ValueError(f"Archived context differs on published {role}/{pid}/{field}")
                for row in archived:
                    mode, confirmed = row.get("mode"), row.get("confirmed")
                    if mode not in ("projected", "confirmed") or type(confirmed) is not bool or confirmed != (mode == "confirmed"):
                        raise ValueError(f"Ambiguous projection/confirmation on {role}/{pid}/{field}")
                    if field == "goalie_start_observations" and confirmed != (str(row.get("goalie_status") or "").upper() == "CONFIRMED"):
                        raise ValueError(f"Goalie confirmation disagrees with the source status on {pid}")
                    if field == "deployment_observations" and row.get("role_projection_method") and row.get("not_current_role_confirmation") is not True:
                        raise ValueError(f"An inferred deployment is mislabeled as current on {pid}")
                    if not row.get("snapshot_artifact_id") or not (row.get("published_at") or row.get("snapshot_as_of")):
                        raise ValueError(f"Context is missing its dated source receipt on {role}/{pid}/{field}")
                    counts[(field, mode)] += 1
    return {f"{field}:{mode}": n for (field, mode), n in sorted(counts.items())}


def verify_finished_game(ledger, official):
    if str(official.get("gameState")) not in ("FINAL", "OFF"):
        raise ValueError("Cannot check final goal credit for an unfinished game")
    game = str(official["id"])
    actual_goals = {as_key(e): e for c in ledger["skaters"].values()
                    for e in c.get("official_goal_events", []) if str(e["gameId"]) == game}
    actual_goalie_events = {as_key(e): e for c in ledger["goalies"].values()
                            for e in c.get("official_goal_events", []) if str(e["gameId"]) == game}
    results = []
    for play in official["plays"]:
        if play.get("typeDescKey") != "goal" or play["periodDescriptor"].get("periodType") == "SO":
            continue
        p = play["details"]
        key = (game, str(play["eventId"]))
        got, goalie_mirror = actual_goals.pop(key, None), actual_goalie_events.pop(key, None)
        expected = (str(p["scoringPlayerId"]), str(p.get("goalieInNetId") or ""),
                    play["periodDescriptor"]["number"], play["timeInPeriod"])
        if not got or event_credit(got) != expected or (expected[1] and
                (not goalie_mirror or event_credit(goalie_mirror) != expected)) or (not expected[1] and goalie_mirror):
            raise ValueError(f"Different goal credit or missing mirror for {key}")
        results.append({"game_id": game, "event_id": key[1], "shooter_id": expected[0],
                        "goalie_id": expected[1] or None, "period": expected[2], "clock": expected[3]})
    if actual_goals or actual_goalie_events:
        raise ValueError(f"Ledger has extra events for final game {game}")
    return results


def as_key(e):
    return str(e["gameId"]), str(e["eventId"])


def event_credit(e):
    return str(e.get("shooterId")), str(e.get("goalieId") or ""), e.get("period"), e.get("timeInPeriod")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("ledger", type=Path)
    parser.add_argument("context", type=Path)
    parser.add_argument("--official-game", action="append", type=Path, default=[])
    args = parser.parse_args()
    ledger, context = (json.loads(p.read_bytes()) for p in (args.ledger, args.context))
    report = {"ledger_generated_at": ledger["generated_at"], "context": verify_context(ledger, context),
              "finished_games": [verify_finished_game(ledger, json.loads(p.read_bytes())) for p in args.official_game]}
    print(json.dumps(report, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
