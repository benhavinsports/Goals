"""Offline route-integrity audit. No predictions, ranking or Core generation.

Usage: python unrestricted/route_integrity_audit.py saved_run.json
Input must be an archived run, not a live feed. Does not mutate input.
"""
import argparse
import json
from collections import Counter

def audit(run):
    counts = Counter()
    findings = []
    for player in run.get("evaluated", []):
        for index, route in enumerate(player.get("routes", [])):
            counts["routes_examined"] += 1
            mechanism = (route.get("action"), route.get("target"))
            identity = dict(game_id=player.get("game_id"),
                            player_id=player.get("player_id"),
                            route_index=index, action=mechanism[0],
                            target=mechanism[1], unit=route.get("unit"),
                            creation=route.get("creation"),
                            origin=route.get("origin"),
                            breakdown=route.get("breakdown"))
            for field in ("scorer_goals", "goalie_goals", "creation_goals"):
                for event in route.get(field, []):
                    action = event.get("finishingAction")
                    target = event.get("goalieTarget")
                    mismatches = []
                    if action and mechanism[0] and action != mechanism[0]:
                        mismatches.append("action")
                    if target and mechanism[1] and target != mechanism[1]:
                        mismatches.append("target")
                    if mismatches:
                        counts[field + "_raw_field_mismatch"] += 1
                        findings.append(dict(route=identity, evidence=field,
                            event=[event.get("gameId"), event.get("eventId")],
                            mismatches=mismatches, observed=[action, target]))
                    if not action or not target:
                        counts[field + "_raw_field_incomplete"] += 1
    return dict(date=run.get("date"), mode="offline_diagnostic_only",
                counts=dict(counts), findings=findings,
                caveat="Raw-field discrepancies require taxonomy normalization and manual review; not proof of invalid evidence.")

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archived_run")
    args = parser.parse_args()
    with open(args.archived_run, encoding="utf-8") as f:
        print(json.dumps(audit(json.load(f)), indent=2))

if __name__ == "__main__":
    main()
