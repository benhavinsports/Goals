"""Separate shot release from timing/rebound context, without erasing evidence."""
import argparse
import json
from pathlib import Path
from urllib.parse import urlsplit
import zipfile

from .ledger_identity_evidence import canonical, sha
from .ledger_recovery_batch import verified_goal_plays

RELEASE = {"wrist", "snap", "slap", "backhand"}
CONTEXT = {"one_timer": "timing", "put_back": "rebound_finish"}


def split_finish(values, official):
    """Only split one documented release plus a different kind of observation."""
    if len(values) != 2 or official not in RELEASE or official not in values:
        return None
    other = next(iter(values - {official}))
    if other not in CONTEXT:
        return None
    return {"release": official, CONTEXT[other]: other}


def reconcile(batch, ledger, scouting, archive):
    if (scouting["season"], scouting["ledger_as_of"]) != (batch["season"], batch["as_of"]):
        raise ValueError("Scouting receipts do not match the queue snapshot")
    open_items = batch["remaining_event_review_queue"]
    targets = {j["event_id"]: j for j in open_items
               if j["field"] == "finishingAction" and j["state"] == "disputed"}
    observations = {r["observation_id"].split(":")[-1]: r for r in scouting["observations"]}
    reconciled = {}
    for event, facts, play, _, receipt, capture in verified_goal_plays(batch, ledger, archive, targets):
        conflict = scouting["conflicts"].get(event, {}).get("finishingAction", {})
        variants = {json.loads(value): refs for value, refs in conflict.items()}
        official = play["details"].get("shotType")
        split = split_finish(set(variants), official)
        if not split or not facts["goalie"]:
            continue
        # The joined sidecar must retain the exact identity and field-specific
        # provenance for each claim. Non-NHL claims are not adjudicated here.
        witnesses = {}
        for value, references in variants.items():
            rows = []
            for ref in references:
                row = observations.get(ref, {})
                claim = row.get("claims", {}).get("finishingAction", {})
                url = urlsplit(claim.get("source_uri") or "")
                raw = row.get("raw_value", {})
                expected_event = f"nhl:game:{raw.get('gameId')}:event:{raw.get('eventId')}"
                token = {k: row.get(k) for k in ("dataset", "dataset_observed_at", "raw_value")}
                if (row.get("status") == "linked" and sha(token) == ref and expected_event == event
                        and str(raw.get("shooterId")) == facts["scorer"].split(":")[-1]
                        and str(raw.get("goalieId")) == facts["goalie"].split(":")[-1]
                        and raw.get("date") == facts["game_date"] and raw.get("finishingAction") == value
                        and claim.get("value") == value and url.scheme == "https"
                        and url.hostname in {"www.nhl.com", "nhl.com"}
                        and url.path.startswith(("/video/", "/news/"))):
                    rows.append({"observation_id": ref, "source_uri": claim["source_uri"]})
            if rows:
                witnesses[value] = rows
        if set(witnesses) != set(variants):
            continue
        if not any(left["source_uri"] != right["source_uri"]
                   for left in witnesses[official] for right in witnesses[next(iter(set(variants) - {official}))]):
            continue
        reconciled[event] = {"event_id": event, "field": "finishingAction",
                             "status": "reconciled_distinct_dimensions", "value": split,
                             "source_receipts": witnesses, "original_claims": variants,
                             "official_evidence_id": receipt["evidence_id"], "official_source_uri": capture["source_uri"],
                             "raw_payload_sha256": capture["raw_payload_sha256"],
                             "captured_at": capture["retrieved_at"],
                             "affected_roles": targets[event]["affected_roles"]}
    remaining = [row for row in open_items if not
                 (row["event_id"] in reconciled and row["field"] == "finishingAction")]
    return {"schema_version": 1, "season": batch["season"], "as_of": batch["as_of"],
            "scouting_receipts_sha256": sha(scouting),
            "reconciled": [reconciled[k] for k in sorted(reconciled)],
            "remaining_event_review_queue": remaining, "profile_recovery_queue": batch["profile_recovery_queue"],
            "coverage": {"before": len(open_items), "after": len(remaining),
                         "reconciled": len(reconciled), "disputed_before": sum(r["state"] == "disputed" for r in open_items),
                         "disputed_after": sum(r["state"] == "disputed" for r in remaining)}}


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    for name in ("batch", "ledger", "scouting", "archive", "output"):
        cli.add_argument(name, type=Path)
    args = cli.parse_args()
    scouting = json.loads(args.scouting.read_bytes())
    with zipfile.ZipFile(args.archive) as archive:
        result = reconcile(json.loads(args.batch.read_bytes()), json.loads(args.ledger.read_bytes()), scouting, archive)
    args.output.write_text(canonical(result) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
