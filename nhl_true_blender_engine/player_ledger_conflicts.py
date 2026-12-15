"""Attach the frozen Ledger field-review register to exact credited player events.

This is display/audit metadata only. It never replaces a player-card field or
changes any Blender selection rule.
"""
from collections import Counter, defaultdict
from urllib.parse import urlsplit
import re

FIELDS = {"finishingAction", "goalieTarget", "edgeArea", "shooterArchetype"}
STATUSES = {
    "source_conflict",
    "partially_resolved",
    "source_backed",
    "compatible_claims",
    "zone_boundary_unresolved",
}
RESOLVED_STATUSES = {"source_backed", "compatible_claims"}


def _numbered(value, pattern, label):
    match = re.fullmatch(pattern, str(value or ""))
    if not match:
        raise ValueError(f"Invalid {label} in Ledger field-review register: {value!r}")
    return match.group(1)


def _source_variants(raw):
    variants = raw.get("source_variants") or {}
    if not isinstance(variants, dict):
        raise ValueError("Field-review source_variants must be an object")
    clean = {}
    for claim, urls in variants.items():
        values = urls if isinstance(urls, list) else [urls]
        sources = []
        for source in values:
            parsed = urlsplit(str(source or ""))
            if (parsed.scheme != "https" or parsed.hostname not in {"www.nhl.com", "nhl.com"}
                    or parsed.username or parsed.password):
                raise ValueError(f"Untrusted source in field-review register: {source!r}")
            sources.append(str(source))
        if claim and sources:
            clean[str(claim)] = sources
    return clean


def index(payload):
    """Return exact-event review rows and a checked register summary."""
    rows = payload.get("results", []) if isinstance(payload, dict) else []
    if not isinstance(rows, list):
        raise ValueError("Ledger field-review results must be a list")
    grouped = defaultdict(list)
    seen = set()
    statuses = Counter()
    for raw in rows:
        game_id = _numbered(raw.get("event_id"), r"nhl:game:(\d+):event:\d+", "game event")
        event_id = _numbered(raw.get("event_id"), r"nhl:game:\d+:event:(\d+)", "event")
        scorer_id = _numbered(raw.get("scorer"), r"nhl:player:(\d+)", "scorer")
        goalie_id = _numbered(raw.get("goalie"), r"nhl:player:(\d+)", "goalie")
        field = str(raw.get("field") or "")
        status = str(raw.get("status") or "")
        if field not in FIELDS or status not in STATUSES:
            raise ValueError(f"Invalid field-review field/status: {field!r}/{status!r}")
        key = (game_id, event_id, scorer_id, goalie_id)
        unique = (*key, field)
        if unique in seen:
            raise ValueError(f"Duplicate field review: {unique}")
        seen.add(unique)
        resolved = status in RESOLVED_STATUSES
        review = {
            "event_id": raw["event_id"],
            "game_id": game_id,
            "event_id_number": event_id,
            "scorer_id": scorer_id,
            "goalie_id": goalie_id,
            "field": field,
            "status": status,
            "resolved": resolved,
            "source_variants": _source_variants(raw),
            "note": raw.get("note"),
            "review": raw.get("review") or {},
        }
        grouped[key].append(review)
        statuses[status] += 1

    for values in grouped.values():
        values.sort(key=lambda row: row["field"])
    total = len(rows)
    resolved_count = sum(statuses[s] for s in RESOLVED_STATUSES)
    open_count = total - resolved_count
    coverage = payload.get("coverage") or {}
    if coverage.get("disputes_reviewed") is not None and coverage["disputes_reviewed"] != total:
        raise ValueError("Field-review register reviewed count does not match its records")
    if coverage.get("disputes_remaining") is not None and coverage["disputes_remaining"] != open_count:
        raise ValueError("Field-review register open count does not match its statuses")
    summary = {
        "as_of": payload.get("snapshot_as_of") or coverage.get("snapshot_as_of"),
        "total": total,
        "open": open_count,
        "resolved": resolved_count,
        "by_status": dict(sorted(statuses.items())),
        "archive_exact_event_receipts_checked": (payload.get("additional_validation") or {}).get("archive_exact_event_receipts_checked"),
        "broadcast_caption_rechecks": (payload.get("additional_validation") or {}).get("broadcast_caption_rechecks"),
    }
    return dict(grouped), summary


def attach(event, by_event):
    """Attach reviews only when game, event, scorer and goalie all match."""
    key = tuple(str(event.get(k) or "") for k in ("gameId", "eventId", "shooterId", "goalieId"))
    reviews = by_event.get(key)
    if not reviews:
        return event
    event["field_reviews"] = reviews
    open_reviews = [row for row in reviews if not row["resolved"]]
    if open_reviews:
        event["field_conflicts"] = open_reviews
        event["field_review_status"] = "open_conflict"
    else:
        event.pop("field_conflicts", None)
        event["field_review_status"] = "resolved"
    return event
