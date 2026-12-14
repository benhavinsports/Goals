"""Read-only Phase 3 coverage audit for the Phase 2 card preview."""
import argparse
from collections import Counter
import json
from pathlib import Path

from .ledger_identity_evidence import player_id

REQUIRED_EVENT_FIELDS = ("shooterArchetype", "goalieTarget", "finishingAction", "edgeArea")


def audit(cards, ledger):
    if cards["ledger_as_of"] != ledger["as_of"]:
        raise ValueError("Coverage audit requires matching Ledger and card snapshots")
    rows, queue = [], {}
    for group, role in (("skaters", "skater"), ("goalies", "goalie")):
        for base in sorted(ledger[group].values(), key=lambda row: str(row["player_id"])):
            if base.get("active_season_profile") is not True:
                continue
            pid = player_id(base["player_id"])
            card = cards["cards"].get(pid, {})
            profile = card.get("roles", {}).get(role)
            context = card.get("external_context", {})
            ids = sorted(set((profile or {}).get("event_ids", [])))
            fields = {
                "card": "documented" if profile is not None else "missing",
                "name": "documented" if card.get("name") else "missing",
                "edge": context.get("edge_" + role, {}).get("status", "missing"),
                "moneypuck": context.get("moneypuck_" + role, {}).get("status", "missing"),
            }
            if role == "skater":
                hand = base.get("official_handedness") or {}
                fields["handedness"] = "documented" if hand.get("hand") in ("L", "R") and hand.get("source") else "missing"
            summaries = {}
            for field in REQUIRED_EVENT_FIELDS:
                counts = Counter()
                for eid in ids:
                    event = cards["events"][eid]
                    state = event.get("scouting", {}).get(field, {}).get("status", "not_documented")
                    if not event["source_archive_verified"]:
                        state = "unverified_goal"
                    counts[state] += 1
                    if state != "source_backed":
                        job = queue.setdefault((eid, field), {
                            "event_id": eid, "field": field, "state": state,
                            "source": event["official_source_uri"], "affected_roles": [],
                        })
                        job["affected_roles"].append({"player_id": pid, "role": role})
                summaries[field] = {
                    "sample_status": "no_card" if profile is None else "goals_available" if ids else "no_credited_goal_sample",
                    "counts": dict(counts),
                }
            rows.append({"player_id": pid, "name": card.get("name") or base.get("name"),
                         "role": role, "fields": fields, "goal_fields": summaries,
                         "dated_lineup_context": {key: context.get(key, {}).get("status", "not_in_source_snapshot")
                                                  for key in (("lineup", "deployment") if role == "skater" else ("goalie_start",))}})
    totals = {role: {} for role in ("skater", "goalie")}
    for row in rows:
        for field, state in row["fields"].items():
            totals[row["role"]].setdefault(field, Counter())[state] += 1
    repairs = [{"player_id": row["player_id"], "name": row["name"], "role": row["role"],
                "field": field, "state": state} for row in rows
               for field, state in row["fields"].items() if state != "documented"]
    return {"schema_version": 1, "as_of": cards["ledger_as_of"], "season": cards["season"],
            "population": "active_season_profile in supplied Ledger, not a live roster",
            "active_roles": len(rows), "profiles": rows, "profile_field_totals": totals,
            "profile_recovery_queue": repairs,
            "event_review_queue": [queue[k] for k in sorted(queue)]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("cards", "ledger", "output"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    result = audit(json.loads(args.cards.read_bytes()), json.loads(args.ledger.read_bytes()))
    args.output.write_text(json.dumps(result, sort_keys=True, indent=2) + "\n")


if __name__ == "__main__":
    main()
