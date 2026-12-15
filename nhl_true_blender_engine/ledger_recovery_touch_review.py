"""Apply exact, archived goal-touch reviews to a verified Phase 3 replay."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
from zipfile import ZipFile

from .ledger_identity_evidence import canonical, sha
from .ledger_recovery_batch import verified_goal_plays


def queue_identity(batch):
    return sorted((r["event_id"], r["field"], r["state"]) for r in batch["remaining_event_review_queue"])


def earlier_decisions(batch):
    return sorted((r["event_id"], r["field"], canonical(r["value"])) for r in batch["reconciled"])


def apply(reference, replay, scouting, ledger, archive, review, *, prior_review=None, prior_report_sha256=None):
    if (reference["as_of"], reference["season"]) != (replay["as_of"], replay["season"]):
        raise ValueError("Frozen snapshot identity differs")
    if (reference["coverage"] != replay["coverage"] or queue_identity(reference) != queue_identity(replay)
            or earlier_decisions(reference) != earlier_decisions(replay)):
        raise ValueError("Replay differs from the saved queue or earlier decisions")
    if sha(scouting) != replay["scouting_receipts_sha256"]:
        raise ValueError("Scouting evidence differs from the verified replay")
    if (prior_review is None) != (prior_report_sha256 is None):
        raise ValueError("A previous review and its report hash are both required")
    queue = replay["remaining_event_review_queue"]
    if prior_review is not None:
        previous = apply(reference, replay, scouting, ledger, archive, prior_review)
        digest = sha256((canonical(previous) + "\n").encode()).hexdigest()
        if digest != prior_report_sha256:
            raise ValueError("Previous evidence replay did not reproduce the saved report")
        queue = previous["remaining_event_review_queue"]
    disputed = {r["event_id"]: r for r in queue
                if r["state"] == "disputed" and r["field"] == "finishingAction"}
    cases = {r["event_id"]: r for r in review}
    if len(cases) != len(review) or not cases.keys() <= disputed.keys():
        raise ValueError("Reviewed entries must be unique open finishing disputes")
    observations = {r["observation_id"].split(":")[-1]: r for r in scouting["observations"]}
    results = {}
    for event, facts, play, _, receipt, capture in verified_goal_plays(replay, ledger, archive, set(cases)):
        case = cases[event]
        detail = play["details"]
        if (capture["raw_payload_sha256"] != case["gamecenter_sha256"]
                or detail.get("shotType") != case["official_shot_type"]
                or (detail.get("highlightClipSharingUrl") or "").replace("https://nhl.com/", "https://www.nhl.com/", 1) != case["clip_url"]):
            raise ValueError(f"Archived shot or clip differs for {event}")
        conflict = scouting["conflicts"][event]["finishingAction"]
        claims = {json.loads(value): [
            {"observation_id": ref, "uri": observations[ref.split(":")[-1]]["claims"]["finishingAction"]["source_uri"]}
            for ref in refs] for value, refs in conflict.items()}
        if {k: sorted({r["uri"] for r in v}) for k, v in claims.items()} != case["expected_claim_sources"]:
            raise ValueError(f"Source claims differ for {event}")
        results[event] = {**case, "original_claims": claims, "official_evidence_id": receipt["evidence_id"],
                          "status": "reviewed_exact_credited_touch"}
    if results.keys() != cases.keys():
        raise ValueError("One or more exact archive matches were not verified")
    remaining = [r for r in queue
                 if not (r["field"] == "finishingAction" and r["event_id"] in results)]
    report = {"schema_version": 1, "season": replay["season"], "as_of": replay["as_of"],
            "reference_scouting_sha256": reference["scouting_receipts_sha256"],
            "replayed_scouting_sha256": replay["scouting_receipts_sha256"],
            "coverage": {"before": len(queue), "after": len(remaining),
                         "disputed_before": sum(r["state"] == "disputed" for r in queue),
                         "disputed_after": sum(r["state"] == "disputed" for r in remaining),
                         "reviewed": len(results)},
            "reviewed": [results[k] for k in sorted(results)],
            "remaining_event_review_queue": remaining,
            "profile_recovery_queue": replay["profile_recovery_queue"]}
    if prior_report_sha256:
        report["prior_report_sha256"] = prior_report_sha256
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("reference", "replayed", "scouting", "ledger", "archive", "review", "output"):
        parser.add_argument(name, type=Path)
    parser.add_argument("--prior-review", type=Path)
    parser.add_argument("--prior-report-sha256")
    a = parser.parse_args()
    read = lambda p: json.loads(p.read_bytes())
    with ZipFile(a.archive) as archive:
        report = apply(read(a.reference), read(a.replayed), read(a.scouting), read(a.ledger), archive, read(a.review),
                       prior_review=read(a.prior_review) if a.prior_review is not None else None,
                       prior_report_sha256=a.prior_report_sha256)
    with a.output.open("x", encoding="utf-8") as out:
        out.write(canonical(report) + "\n")
    print(canonical(report["coverage"]))


if __name__ == "__main__":
    main()
