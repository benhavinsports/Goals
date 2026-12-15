"""Build the public caption review queue from the final, audited player ledger."""
import argparse
import json
from pathlib import Path

FIELDS = ("finishingAction", "goalieTarget", "edgeArea", "shooterArchetype")
MISSING_STATES = {"unverified", "present_without_field_receipt"}


def event_key(row):
    return tuple(str(row.get(k) or "") for k in ("gameId", "eventId", "shooterId", "goalieId"))


def build(snapshot, audit, collected):
    cards_by_event = {}
    for card in snapshot.get("skaters", {}).values():
        for event in card.get("joined_goal_events", []) or []:
            cards_by_event[event_key(event)] = (event, card)

    captions_by_event = {}
    for row in collected.get("review_queue", []) or []:
        key = tuple(str(row.get(k) or "") for k in ("gameId", "eventId", "shooterId", "goalieId"))
        captions_by_event[key] = row

    queue = []
    for event in audit.get("event_rows", []):
        key = (str(event.get("game_id") or ""), str(event.get("event_id") or ""),
               str(event.get("shooter") or ""), str(event.get("goalie") or ""))
        states = event.get("fields") or {}
        missing = [field for field in FIELDS if (states.get(field) or {}).get("state") in MISSING_STATES]
        if not missing:
            continue

        player_event, card = cards_by_event.get(key, ({}, {}))
        row = dict(captions_by_event.get(key, {}))
        row.update({
            "gameId": key[0], "eventId": key[1], "shooterId": key[2],
            "goalieId": key[3] or None,
            "shooterName": player_event.get("shooterName") or card.get("name") or row.get("shooterName"),
            "date": event.get("date"),
            "emptyNet": event.get("empty_net"),
            "clip": player_event.get("clip") or row.get("clip"),
            "pbp_source": event.get("official_record"),
            "review_status": "needs_review",
            "missing_fields": missing,
            "annotation_fields": [field for field in FIELDS if (states.get(field) or {}).get("state") == "source_backed"],
            "conflicting_fields": [field for field in FIELDS if (states.get(field) or {}).get("state") == "conflicting"],
            "no_receipt_fields": [field for field in FIELDS if (states.get(field) or {}).get("state") == "present_without_field_receipt"],
            "not_applicable_fields": [field for field in FIELDS if (states.get(field) or {}).get("state") == "not_applicable"],
            "field_states": {field: states.get(field) for field in FIELDS},
        })
        row["source"] = row.get("source") or row.get("clip") or event.get("official_record")
        row["reason_code"] = row.get("reason_code") or "field_missing_in_final_audit"
        queue.append(row)

    coverage = dict(collected.get("coverage") or {})
    coverage.update({
        "caption_review_queue_records": len(queue),
        "caption_review_queue_field_gaps": sum(len(row["missing_fields"]) for row in queue),
        "audit_unverified_field_records": sum(states.get("unverified", 0) for states in audit.get("event_field_states", {}).values()),
        "audit_present_without_receipt_field_records": sum(states.get("present_without_field_receipt", 0) for states in audit.get("event_field_states", {}).values()),
        "audit_conflicting_field_records": sum(states.get("conflicting", 0) for states in audit.get("event_field_states", {}).values()),
        "audit_not_applicable_field_records": sum(states.get("not_applicable", 0) for states in audit.get("event_field_states", {}).values()),
        "audit_source_backed_field_records": sum(states.get("source_backed", 0) for states in audit.get("event_field_states", {}).values()),
        "audit_as_of": audit.get("generated_at"),
        "review_queue_matches_final_audit": True,
    })
    if coverage["caption_review_queue_field_gaps"] != coverage["audit_unverified_field_records"] + coverage["audit_present_without_receipt_field_records"]:
        raise ValueError("Caption review queue field gaps do not match final audit unsupported fields")
    return {
        "season": audit.get("season"),
        "observed_at": audit.get("generated_at"),
        "input_goal_clip_sha256": collected.get("input_goal_clip_sha256"),
        "coverage": coverage,
        "review_queue_version": 1,
        "review_queue": queue,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", type=Path)
    parser.add_argument("audit", type=Path)
    parser.add_argument("captions", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    snapshot = json.loads(args.snapshot.read_text())
    audit = json.loads(args.audit.read_text())
    collected = json.loads(args.captions.read_text())
    result = build(snapshot, audit, collected)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, separators=(",", ":")) + "\\n", encoding="utf-8")
    print(json.dumps(result["coverage"], sort_keys=True))


if __name__ == "__main__":
    main()