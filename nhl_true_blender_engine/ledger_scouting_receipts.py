"""Link existing scouting annotations to credited goals without changing either input."""

import argparse
from collections import Counter, defaultdict
from datetime import datetime
import json
from pathlib import Path

from .ledger_identity_evidence import build, canonical, number_id, sha

FIELDS = {
    "shooterArchetype": "shooterArchetypeSource",
    "goalieTarget": "goalieTargetSource",
    "finishingAction": "finishingActionSource",
    "edgeArea": "edgeAreaSource",
    "opportunityOrigin": "opportunityOriginSource",
    "delivery": "deliverySource",
    "defensiveBreakdown": "defensiveBreakdownSource",
    "providerOriginZone": "providerOriginSource",
}


def records(snapshot, datasets):
    for group, events in (("skaters", "goals"), ("goalies", "concessions")):
        for card in snapshot[group].values():
            for row in card.get("scouting", {}).get(events, []):
                yield "saved_scouting", None, row
    for label, doc in datasets.items():
        for row in doc["annotations"]:
            yield label, doc.get("observed_at") or doc.get("as_of"), row


def stamp(value):
    try:
        candidate = datetime.fromisoformat(value)
        return value if candidate.utcoffset() is not None else None
    except (ValueError, TypeError):
        return None


def join(snapshot, manifest, datasets, previous=None):
    bundle = build(snapshot)
    season = bundle["season"]
    if manifest["season"] != season:
        raise ValueError("Archive and Ledger seasons disagree")
    prior = previous or {}
    if prior and (prior.get("season") != season or prior.get("schema_version") != 1):
        raise ValueError("Prior scouting export must use the same season and schema")
    feeds = manifest["ledger_receipt_links"]
    goals = {}
    for receipt in bundle["receipts"]:
        link = feeds.get(receipt["evidence_id"], {})
        capture = manifest["games"].get(receipt["source_record_id"].split("/")[0], {})
        confirmed = (link.get("status") == "matches" and
                     link.get("source_record_id") == receipt["source_record_id"] and
                     bool(capture.get("capture_id")) and
                     link.get("capture_id") == capture["capture_id"])
        goals[receipt["source_record_id"]] = (receipt, capture["capture_id"] if confirmed else None)

    inputs = {}
    for item in prior.get("observations", []):
        identity = {k: item[k] for k in ("dataset", "dataset_observed_at", "raw_value")}
        if sha(identity) != item["observation_id"]:
            raise ValueError("Prior scouting observation was altered")
        inputs[item["observation_id"]] = identity
    current_ids = set()
    for label, observed, row in records(snapshot, datasets):
        if not any(row.get(field) not in (None, "", [], {}) for field in FIELDS):
            continue
        identity = {"dataset": label, "dataset_observed_at": stamp(observed), "raw_value": row}
        inputs[sha(identity)] = identity
        current_ids.add(sha(identity))

    observations, claims = [], defaultdict(lambda: defaultdict(dict))
    counts = Counter()
    for oid, identity in sorted(inputs.items()):
        row = identity["raw_value"]
        status, receipt, capture = "invalid_event_key", None, None
        try:
            game = number_id(row.get("gameId"), r"20[0-9]{8}")
            event = number_id(row.get("eventId"), r"[1-9][0-9]*")
            if not game.startswith(season[:4] + "02"):
                status = "outside_current_season"
            else:
                receipt, capture = goals.get(f"{game}/{event}", (None, None))
                status = "missing_official_goal" if not receipt else "upstream_not_verified"
                if receipt:
                    facts = receipt["normalized_value"]
                    expected_goalie = facts["goalie"].split(":")[-1] if facts["goalie"] else ""
                    if (str(row.get("shooterId") or "") != facts["scorer"].split(":")[-1]
                        or str(row.get("goalieId") or "") != expected_goalie
                        or row.get("date") != facts["game_date"]):
                        status = "identity_or_date_mismatch"
                    elif capture:
                        status = "linked"
        except ValueError:
            pass
        claims_out = {}
        for field, source_key in FIELDS.items():
            value = row.get(field)
            if value in (None, "", [], {}):
                continue
            source = row.get(source_key) or row.get("annotation_source")
            if not source and identity["dataset"] != "saved_scouting":
                source = row.get("source")
            source = source if isinstance(source, str) and source.startswith("https://") else None
            claims_out[field] = {"value": value, "source_uri": source}
            if status == "linked" and source:
                claims[receipt["entity_id"]][field].setdefault(canonical(value), []).append(oid)
            if status == "linked" and not source:
                counts["linked_fields_without_source"] += 1
        observations.append({
            **identity, "observation_id": oid, "present_in_input": oid in current_ids,
            "status": status, "claims": claims_out,
            "published_at": stamp(row.get("published_at")),
            "official_event_id": receipt["entity_id"] if status == "linked" else None,
            "official_evidence_id": receipt["evidence_id"] if status == "linked" else None,
            "upstream_capture_id": capture if status == "linked" else None,
        })
        counts[status] += 1
    conflicts = {eid: {field: variants for field, variants in fields.items() if len(variants)>1}
                 for eid, fields in claims.items() if any(len(v)>1 for v in fields.values())}
    return {
        "schema_version": 1, "season": season, "ledger_as_of": bundle["snapshot_as_of"],
        "coverage": {**counts, "sourced_goals": len(claims), "conflicting_goals": len(conflicts)},
        "conflicts": conflicts, "observations": observations,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ledger", type=Path)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--annotations", type=Path, action="append", default=[])
    parser.add_argument("--previous", type=Path)
    args = parser.parse_args()
    def read(path):
        return json.loads(path.read_bytes())
    if len({path.name for path in args.annotations}) != len(args.annotations):
        parser.error("Annotation input basenames must be unique")
    out = join(read(args.ledger), read(args.manifest),
               {path.name: read(path) for path in args.annotations},
               read(args.previous) if args.previous else None)
    with args.output.open("x", encoding="utf-8") as file:
        file.write(canonical(out) + "\n")
    print(canonical(out["coverage"]))


if __name__ == "__main__":
    main()
