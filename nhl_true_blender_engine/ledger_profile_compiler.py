"""Compile a read-only preview of player and goalie cards from Phase 1 evidence."""

import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path

from .ledger_identity_evidence import build, canonical, player_id, sha
from .ledger_scouting_receipts import FIELDS


def _source(uri):
    return isinstance(uri, str) and uri.startswith("https://")


def _gather(snapshot, scouting, archive):
    official = build(snapshot)
    if {official["season"], scouting["season"], archive["season"]} != {official["season"]}:
        raise ValueError("Evidence seasons disagree")
    if scouting["ledger_as_of"] != official["snapshot_as_of"] or archive["ledger_as_of"] != official["snapshot_as_of"]:
        raise ValueError("Use the same Ledger snapshot for all three inputs")
    receipts = {receipt["evidence_id"]: receipt for receipt in official["receipts"]}
    if len(receipts) != official["current_credited_goal_count"]:
        raise ValueError("Official Ledger contains conflicting goals in the same snapshot")
    claims, excluded = defaultdict(lambda: defaultdict(dict)), Counter()
    for note in scouting["observations"]:
        raw = note["raw_value"]
        identity = {key: note[key] for key in ("dataset", "dataset_observed_at", "raw_value")}
        if sha(identity) != note["observation_id"]:
            raise ValueError("Scouting note hash mismatch")
        if note["status"] != "linked":
            excluded[note["status"]] += 1
            continue
        rid = note["official_evidence_id"]
        receipt = receipts.get(rid)
        link = archive["ledger_receipt_links"].get(rid, {})
        if not receipt or link.get("status") != "matches" or not note.get("upstream_capture_id"):
            raise ValueError("Scouting note has no matching official response")
        facts = receipt["normalized_value"]
        goalie = (facts["goalie"] or "").split(":")[-1]
        event_key = f"{raw.get('gameId')}/{raw.get('eventId')}"
        game_capture = archive["games"].get(event_key.split("/")[0], {})
        if (link.get("capture_id") != note["upstream_capture_id"] or
            link.get("capture_id") != game_capture.get("capture_id") or
            link.get("source_record_id") != event_key or receipt["source_record_id"] != event_key or
            receipt["entity_id"] != note["official_event_id"] or
            str(raw.get("shooterId") or "") != facts["scorer"].split(":")[-1] or
            str(raw.get("goalieId") or "") != goalie or raw.get("date") != facts["game_date"]):
            raise ValueError("Scouting note does not belong to credited goal")
        for field, key in FIELDS.items():
            value = raw.get(field)
            if value in (None, "", [], {}):
                continue
            source = raw.get(key) or raw.get("annotation_source")
            if not source and note["dataset"] != "saved_scouting":
                source = raw.get("source")
            if not _source(source):
                continue
            refs = claims[receipt["entity_id"]][field].setdefault(canonical(value), {"value":value,"refs":{}})
            refs["refs"][note["observation_id"]] = {"note_id":note["observation_id"],"source_uri":source}
    return official, claims, excluded


def compile_cards(snapshot, scouting, archive):
    official, claims, excluded = _gather(snapshot, scouting, archive)
    games, cards, events = archive["games"], {}, {}
    for group, role in (("skaters", "skater"), ("goalies", "goalie")):
        for profile in snapshot[group].values():
            pid = player_id(profile["player_id"])
            card = cards.setdefault(pid, {"player_id":pid,"name":None,"roles":{}})
            name = profile.get("name") or profile.get("display_name")
            if name and not card["name"]:
                card["name"] = name
            card["roles"][role] = {"position":profile.get("position"), "event_ids":[]}
    for receipt in official["receipts"]:
        event_id, facts = receipt["entity_id"], receipt["normalized_value"]
        link = archive["ledger_receipt_links"].get(receipt["evidence_id"], {})
        capture = games.get(receipt["source_record_id"].split("/")[0], {})
        archived = (link.get("status") == "matches" and link.get("source_record_id") == receipt["source_record_id"]
                    and bool(capture.get("capture_id")) and link.get("capture_id") == capture["capture_id"])
        event = {"official_goal":facts, "official_evidence_id":receipt["evidence_id"],
                 "official_source_uri":receipt["source_uri"], "source_archive_verified":archived, "scouting":{}}
        for field, variants in sorted(claims[event_id].items()):
            event["scouting"][field] = {
                "status":"disputed" if len(variants) > 1 else "source_backed",
                "variants":[{"value":v["value"],"sources":list(dict(sorted(v["refs"].items())).values())}
                            for _, v in sorted(variants.items())],
            }
        events[event_id] = event
        for role, who in (("skater", "scorer"), ("goalie", "goalie")):
            pid = facts[who]
            if pid is not None:
                cards[pid]["roles"][role]["event_ids"].append(event_id)
    role_counts = Counter()
    for card in cards.values():
        for role, profile in card["roles"].items():
            ids = sorted(profile["event_ids"])
            profile["event_ids"] = ids
            profile["recorded_goals"] = len(ids)
            profile["archive_verified_events"] = sum(events[e]["source_archive_verified"] for e in ids)
            profile["status"] = "credited_goals_recorded" if ids else "no_credited_goals_in_snapshot"
            field_coverage = {}
            for field in FIELDS:
                states, values = Counter(), Counter()
                for eid in ids:
                    observation = events[eid]["scouting"].get(field, {})
                    status = observation.get("status", "not_documented")
                    states[status] += 1
                    if status == "source_backed":
                        values[canonical(observation["variants"][0]["value"])] += 1
                field_coverage[field] = {
                    "source_backed":states["source_backed"], "disputed":states["disputed"],
                    "not_documented":states["not_documented"],
                    "sample_status":"goals_available" if ids else "no_credited_goal_sample",
                    "documented_values":[{"value":json.loads(v),"goal_count":n} for v,n in sorted(values.items())],
                }
            profile["scouting_coverage"] = field_coverage
            role_counts[role] += 1
    return {"schema_version":1,"season":official["season"],"ledger_as_of":official["snapshot_as_of"],
            "cards":cards,"events":events,"coverage":{
                "player_cards":len(cards),"named_cards":sum(bool(c["name"]) for c in cards.values()),
                "skater_cards":role_counts["skater"],"goalie_cards":role_counts["goalie"],
                "credited_goals":len(events),
                "archive_verified_goals":sum(e["source_archive_verified"] for e in events.values()),
                "goals_with_source_backed_or_disputed_notes":sum(bool(e["scouting"]) for e in events.values()),
                "goals_with_disputed_fields":sum(any(f["status"]=="disputed" for f in e["scouting"].values()) for e in events.values()),
                "scouting_notes_excluded_by_reason":dict(excluded)}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("ledger","scouting_receipts","archive_manifest","output"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    def read(path):
        return json.loads(path.read_bytes())
    product = compile_cards(read(args.ledger), read(args.scouting_receipts), read(args.archive_manifest))
    with args.output.open("x", encoding="utf-8") as f:
        f.write(canonical(product) + "\n")
    print(canonical(product["coverage"]))


if __name__ == "__main__":
    main()
