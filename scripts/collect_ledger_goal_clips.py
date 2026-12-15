"""Collect exact-goal clip annotations and retain a field-level review queue.

Only short excerpts are stored; each full caption is fingerprinted and linked
to its exact NHL clip so unmatched evidence is reviewable without inventing fields.
"""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from html.parser import HTMLParser
import hashlib
import json
from pathlib import Path
import re
from urllib.request import Request

from unrestricted.nhl_official_inputs import open_public
from unrestricted.nhl_recap_evidence import normalize
from nhl_true_blender_engine.player_ledger_clips import annotation, clip_id

FIELDS = ("finishingAction", "goalieTarget", "edgeArea", "shooterArchetype")
FIELD_SOURCES = {"finishingAction": "ledgerFinishSource", "goalieTarget": "ledgerTargetSource",
                 "edgeArea": "edgeAreaSource", "shooterArchetype": "shooterArchetypeSource"}


class Description(HTMLParser):
    value = None

    def handle_starttag(self, tag, attrs):
        if tag == "meta":
            attrs = dict(attrs)
            if attrs.get("name") == "description":
                self.value = attrs.get("content")


def fetch(goal):
    clip = goal.get("clip")
    if not clip_id(clip):
        return None
    url = clip.replace("https://nhl.com/", "https://www.nhl.com/", 1)
    try:
        req = Request(url, headers={"User-Agent": "Mozilla/5.0", "Accept": "text/html"})
        with open_public(req, timeout=12) as res:
            if clip_id(res.geturl()) != clip_id(url):
                return None
            body = res.read(2000000).decode("utf-8", "replace")
        parser = Description()
        parser.feed(body)
    except (OSError, ValueError):
        return None
    if parser.value and len(parser.value) > 25:
        return url, parser.value
    return None


def input_fingerprint(ledger):
    """Fingerprint credited goal identities and evidence URLs, not volatile build timestamps."""
    goals = [row for player in ledger["skaters"].values()
             for row in player.get("official_goal_events", []) or []]
    keys = sorted(tuple(str(row.get(k) or "") for k in
                        ("gameId", "eventId", "shooterId", "goalieId", "clip", "trackingReplay"))
                  for row in goals)
    payload = json.dumps(keys, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()

def review_record(goal, caption, row):
    """Retain every applicable field gap with an exact event/source receipt."""
    clip = goal.get("clip")
    if not clip_id(clip):
        reason = "no_official_goal_clip"
        source = None
        description = ""
    elif caption is None:
        reason = "caption_unavailable"
        source = clip
        description = ""
    else:
        source, description = caption
        scorer = " ".join(normalize(goal.get("shooterName") or "").split())
        normalized = " ".join(normalize(description or "").split())
        if not scorer:
            reason = "credited_scorer_name_missing"
        elif not re.match(r"^" + re.escape(scorer) + r"\b", normalized):
            reason = "credited_scorer_not_at_caption_start"
        elif not row:
            reason = "no_unique_supported_field_pattern"
        else:
            reason = "caption_supports_only_subset_of_fields"

    applicable = ["finishingAction", "edgeArea", "shooterArchetype"]
    if goal.get("emptyNet") is False:
        applicable.append("goalieTarget")
    annotated = []
    for field in FIELDS:
        if not row or not row.get(field):
            continue
        receipt = row.get(FIELD_SOURCES[field])
        if isinstance(receipt, str) and receipt.startswith("https://"):
            annotated.append(field)
    missing = [field for field in applicable if field not in annotated]
    if not missing:
        return None

    words = " ".join(description.split()).split()
    excerpt = " ".join(words[:20]) if words else None
    return {
        "gameId": str(goal.get("gameId") or ""),
        "eventId": str(goal.get("eventId") or ""),
        "shooterId": str(goal.get("shooterId") or ""),
        "goalieId": str(goal.get("goalieId") or "") or None,
        "shooterName": goal.get("shooterName"),
        "date": goal.get("date"),
        "emptyNet": goal.get("emptyNet"),
        "clip": clip,
        "trackingReplay": goal.get("trackingReplay"),
        "officialEventSource": goal.get("source"),
        "source": source,
        "review_status": "needs_review",
        "reason_code": reason,
        "applicable_fields": applicable,
        "annotation_fields": annotated,
        "missing_fields": missing,
        "description_sha256": hashlib.sha256(description.encode("utf-8")).hexdigest() if description else None,
        "description_word_count": len(words) if description else 0,
        "review_excerpt": excerpt,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ledger", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--workers", type=int, default=12, choices=range(1, 33), metavar="1–32")
    args = parser.parse_args()
    ledger = json.loads(args.ledger.read_text())
    official = ledger["official_season_coverage"]
    goals = [r for player in ledger["skaters"].values() for r in player["official_goal_events"]]
    available = [r for r in goals if clip_id(r.get("clip"))]
    captions = {}
    reviewed = 0
    observations = []
    existing_by_event = {}
    for card in ledger["skaters"].values():
        for event in card.get("joined_goal_events", []) or []:
            key = tuple(str(event.get(k) or "") for k in ("gameId", "eventId", "shooterId", "goalieId"))
            existing_by_event[key] = event
    current_by_event = {key: dict(value) for key, value in existing_by_event.items()}
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        for goal, caption in zip(available, pool.map(fetch, available)):
            key = tuple(str(goal.get(k) or "") for k in ("gameId", "eventId", "shooterId", "goalieId"))
            captions[key] = caption
            if caption:
                reviewed += 1
                row = annotation(goal, *caption)
                if row:
                    observations.append(row)
                    current = current_by_event.setdefault(key, {})
                    for field in FIELDS:
                        if not row.get(field):
                            continue
                        source_key = FIELD_SOURCES[field]
                        receipt = row.get(source_key) or row.get("source")
                        if not current.get(field):
                            current[field] = row[field]
                            if receipt:
                                current[source_key] = receipt
                        elif current.get(field) == row[field] and not current.get(source_key) and receipt:
                            current[source_key] = receipt

    review_queue = []
    for goal in goals:
        key = tuple(str(goal.get(k) or "") for k in ("gameId", "eventId", "shooterId", "goalieId"))
        record = review_record(goal, captions.get(key), current_by_event.get(key))
        if record:
            review_queue.append(record)

    empty_net = [goal for goal in goals if goal.get("emptyNet") is True]
    empty_net_keys = {
        tuple(str(goal.get(k) or "") for k in ("gameId", "eventId", "shooterId", "goalieId"))
        for goal in empty_net
    }
    empty_net_rows = [row for row in observations
                      if tuple(str(row.get(k) or "") for k in ("gameId", "eventId", "shooterId", "goalieId")) in empty_net_keys]
    field_counts = Counter(field for row in observations for field in FIELDS if row.get(field))
    coverage = {
        "credited_goals": len(goals),
        "goals_with_official_clip": len(available),
        "descriptions_reviewed": reviewed,
        "sourced_event_records": len(observations),
        "field_annotations": dict(sorted(field_counts.items())),
        "caption_review_queue_records": len(review_queue),
        "caption_review_queue_field_gaps": sum(len(row["missing_fields"]) for row in review_queue),
        "caption_unavailable": sum(row["reason_code"] == "caption_unavailable" for row in review_queue),
        "no_official_clip": sum(row["reason_code"] == "no_official_goal_clip" for row in review_queue),
        "empty_net_goals": len(empty_net),
        "empty_net_goals_with_official_clip": sum(bool(clip_id(row.get("clip"))) for row in empty_net),
        "empty_net_descriptions_reviewed": sum(
            bool(captions.get(tuple(str(row.get(k) or "") for k in ("gameId", "eventId", "shooterId", "goalieId"))))
            for row in empty_net
        ),
        "empty_net_sourced_event_records": len(empty_net_rows),
        "empty_net_field_annotations": dict(sorted(Counter(
            field for row in empty_net_rows for field in FIELDS if row.get(field)
        ).items())),
    }
    report = {
        "season": official["season"],
        "observed_at": datetime.now(timezone.utc).isoformat(),
        "input_goal_clip_sha256": input_fingerprint(ledger),
        "coverage": coverage,
        "annotations": observations,
        "review_queue_version": 1,
        "review_queue": review_queue,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
    print(json.dumps(coverage, sort_keys=True))


if __name__ == "__main__":
    main()
