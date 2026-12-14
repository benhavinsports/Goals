"""Phase 1 read-only identity and official-goal receipt export from the existing Ledger."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from datetime import date, datetime
from pathlib import Path

SCHEMA_VERSION = 1
PARSER_VERSION = "official-ledger-goal-v1"
CLAIM_FIELDS = ("scorer", "goalie", "empty_net", "game_date", "period", "period_time")


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def sha(value):
    return hashlib.sha256(canonical(value).encode("utf-8")).hexdigest()


def number_id(value, pattern):
    if type(value) not in (str, int) or not re.fullmatch(pattern, str(value)):
        raise ValueError(f"Invalid NHL identity: {value!r}")
    return str(value)


def player_id(value):
    return "nhl:player:" + number_id(value, r"[1-9][0-9]{6}")


def official_goal(row, season):
    game = number_id(row["gameId"], season[:4] + r"02[0-9]{4}")
    event = number_id(row["eventId"], r"[1-9][0-9]*")
    game_key = f"nhl:game:{game}"
    event_key = f"{game_key}:event:{event}"
    source = f"https://api-web.nhle.com/v1/gamecenter/{game}/play-by-play"
    if row["source"] != source:
        raise ValueError(f"Official goal source does not match {event_key}")
    goalie = player_id(row["goalieId"]) if row.get("goalieId") is not None else None
    empty = row["emptyNet"]
    if type(empty) is not bool or empty != (goalie is None):
        raise ValueError(f"Inconsistent goalie/empty-net receipt for {event_key}")
    observed_at = row["observed_at"]
    if datetime.fromisoformat(observed_at).utcoffset() is None:
        raise ValueError(f"Observation must have a timezone for {event_key}")
    facts = {
        "scorer": player_id(row["shooterId"]), "goalie": goalie, "empty_net": empty,
        "game_date": date.fromisoformat(row["date"]).isoformat(), "period": row["period"],
        "period_time": row["timeInPeriod"],
    }
    result = {
        "schema_version": SCHEMA_VERSION, "parser_version": PARSER_VERSION, "entity_type": "goal_event",
        "entity_id": event_key, "game_id": game_key, "evidence_type": "official_credited_goal",
        "normalized_value": facts, "source_id": "nhl_gamecenter", "source_uri": source,
        "source_record_id": f"{game}/{event}", "observed_at": observed_at,
        "valid_from": None, "valid_to": None, "retrieved_at": None,
        "verification_status": "verified", "confidence": None, "supersedes_evidence_id": None,
        "raw_value": dict(row), "raw_payload_sha256": sha(row),
    }
    # The available raw value is the archived Ledger event row, not the upstream HTTP payload.
    result["raw_payload_reference"] = "ledger-event-row:sha256:" + result["raw_payload_sha256"]
    return {"evidence_id": "sha256:" + sha(result), **result}


def recheck_receipts(receipts, season):
    by_id = {}
    for receipt in receipts:
        if receipt != official_goal(receipt["raw_value"], season):
            raise ValueError(f"Invalid or modified receipt {receipt.get('evidence_id')}")
        by_id[receipt["evidence_id"]] = receipt
    return sorted(by_id.values(), key=lambda r: r["evidence_id"])


def build(snapshot, previous=None):
    season = number_id(snapshot["official_season_coverage"]["season"], r"[0-9]{8}")
    if previous and (previous["season"] != season or previous["schema_version"] != SCHEMA_VERSION):
        raise ValueError("A prior export must use the same season and schema")
    identities = {}
    observed = []
    current_keys = set()
    for section, role in (("skaters", "skater"), ("goalies", "goalie")):
        for key, card in snapshot[section].items():
            pid = player_id(card["player_id"])
            if pid != player_id(key):
                raise ValueError(f"Profile ID mismatch for {pid}")
            entity = identities.setdefault(pid, {"roles": set()})
            entity["roles"].add(role)
            for row in card["official_goal_events"]:
                receipt = official_goal(row, season)
                if receipt["normalized_value"]["scorer" if role == "skater" else "goalie"] != pid:
                    raise ValueError(f"Receipt is attached to the wrong {role} card: {pid}")
                observed.append(receipt)
                current_keys.add(receipt["entity_id"])
    expected = snapshot["official_season_coverage"]["credited_goals"]
    if len(current_keys) != expected:
        raise ValueError(f"Credited goal count disagrees: {len(current_keys)} versus {expected}")
    prior = (previous or {}).get("receipts", [])
    receipts = recheck_receipts(prior + observed, season)
    events = {}
    for row in receipts:
        eid = row["entity_id"]
        events.setdefault(eid, []).append(row)
        for role, key in (("skater", "scorer"), ("goalie", "goalie")):
            pid = row["normalized_value"][key]
            if pid is not None:
                identities.setdefault(pid, {"roles": set()})["roles"].add(role)
    event_index = {}
    for eid, rows in sorted(events.items()):
        distinct = {k for k in CLAIM_FIELDS if len({canonical(r["normalized_value"][k]) for r in rows}) > 1}
        event_index[eid] = {
            "evidence_ids": [r["evidence_id"] for r in rows],
            "conflicting_fields": sorted(distinct),
            "present_in_current_snapshot": eid in current_keys,
        }
    return {
        "schema_version": SCHEMA_VERSION, "season": season,
        "snapshot_as_of": snapshot["as_of"], "current_credited_goal_count": len(current_keys),
        "players": {k: {"roles": sorted(v["roles"])} for k, v in sorted(identities.items())},
        "events": event_index, "receipts": receipts,
    }


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("snapshot", type=Path)
    cli.add_argument("output", type=Path)
    cli.add_argument("--previous", type=Path, help="Optional prior export. Must be distinct from the new output.")
    args = cli.parse_args()
    previous = json.loads(args.previous.read_text(encoding="utf-8")) if args.previous else None
    bundle = build(json.loads(args.snapshot.read_text(encoding="utf-8")), previous)
    # Exclusive create preserves the historical file and avoids modifying the input.
    with args.output.open("x", encoding="utf-8") as out:
        out.write(canonical(bundle) + "\n")


if __name__ == "__main__":
    main()
