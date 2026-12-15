"""Attach frozen and live Ledger field reviews to exact credited player events.

This is display/audit metadata only. It never replaces a player-card field or
changes any Blender selection rule.
"""
from collections import Counter, defaultdict
from urllib.parse import urlsplit
import hashlib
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
ALLOWED_SOURCE_HOSTS = {
    "www.nhl.com", "nhl.com",
    "canucksarmy.com", "www.canucksarmy.com",
    "reuters.com", "www.reuters.com",
}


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
            if (parsed.scheme != "https" or parsed.hostname not in ALLOWED_SOURCE_HOSTS
                    or parsed.username or parsed.password):
                raise ValueError(f"Untrusted source in field-review register: {source!r}")
            sources.append(str(source))
        if claim and sources:
            clean[str(claim)] = sources
    return clean


def _validate_review_hashes(review):
    if not isinstance(review, dict):
        raise ValueError("Field-review review metadata must be an object")
    for key, value in review.items():
        if not key.endswith("_excerpt") or not isinstance(value, str):
            continue
        hash_key = key + "_sha256"
        expected = review.get(hash_key)
        if expected is None:
            continue
        actual = hashlib.sha256(value.encode("utf-8")).hexdigest()
        if actual != expected:
            raise ValueError(f"Invalid field-review excerpt hash: {hash_key}")


def _registers(payload):
    if isinstance(payload, dict) and isinstance(payload.get("registers"), list):
        return [row for row in payload["registers"] if isinstance(row, dict) and row.get("results")]
    if isinstance(payload, dict) and payload.get("results"):
        return [payload]
    return []


def index(payload):
    """Return exact-event review rows and checked per-register/aggregate summaries."""
    grouped = defaultdict(list)
    seen = set()
    statuses = Counter()
    scopes = defaultdict(Counter)
    register_summaries = []
    archive_receipts = 0
    caption_rechecks = 0
    as_of_values = []

    for number, register in enumerate(_registers(payload), start=1):
        if not isinstance(register, dict):
            raise ValueError("Field-review register must be an object")
        rows = register.get("results", [])
        if not isinstance(rows, list):
            raise ValueError("Ledger field-review results must be a list")
        coverage = register.get("coverage") or {}
        as_of = register.get("snapshot_as_of") or coverage.get("snapshot_as_of")
        scope = str(register.get("scope") or ("frozen" if str(as_of or "").startswith("2026-12-14") else "live"))
        register_id = str(register.get("register_id") or f"{scope}-{str(as_of or number)[:10]}")
        local_statuses = Counter()
        scopes[scope]["resolved"] += 0
        local_total = len(rows)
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
            unique = (*key, field, register_id)
            if unique in seen:
                raise ValueError(f"Duplicate field review: {unique}")
            seen.add(unique)
            resolved = status in RESOLVED_STATUSES
            review_metadata = raw.get("review") or {}
            _validate_review_hashes(review_metadata)
            review = {
                "event_id": raw["event_id"],
                "game_id": game_id,
                "event_id_number": event_id,
                "scorer_id": scorer_id,
                "goalie_id": goalie_id,
                "field": field,
                "status": status,
                "resolved": resolved,
                "register_id": register_id,
                "scope": scope,
                "as_of": as_of,
                "source_variants": _source_variants(raw),
                "note": raw.get("note"),
                "review": review_metadata,
            }
            grouped[key].append(review)
            statuses[status] += 1
            local_statuses[status] += 1
            scopes[scope]["total"] += 1
            scopes[scope]["resolved" if resolved else "open"] += 1

        local_resolved = sum(local_statuses[s] for s in RESOLVED_STATUSES)
        local_open = local_total - local_resolved
        if coverage.get("disputes_reviewed") is not None and coverage["disputes_reviewed"] != local_total:
            raise ValueError(f"Field-review register reviewed count does not match its records: {register_id}")
        if coverage.get("disputes_remaining") is not None and coverage["disputes_remaining"] != local_open:
            raise ValueError(f"Field-review register open count does not match its statuses: {register_id}")
        additional = register.get("additional_validation") or {}
        archive_receipts += int(additional.get("archive_exact_event_receipts_checked") or 0)
        caption_rechecks += int(additional.get("broadcast_caption_rechecks") or 0)
        if as_of:
            as_of_values.append(str(as_of))
        register_summaries.append({
            "register_id": register_id,
            "scope": scope,
            "as_of": as_of,
            "total": local_total,
            "open": local_open,
            "resolved": local_resolved,
            "by_status": dict(sorted(local_statuses.items())),
        })

    for values in grouped.values():
        values.sort(key=lambda row: (row["scope"], row["register_id"], row["field"]))
    total = sum(x["total"] for x in register_summaries)
    open_count = sum(x["open"] for x in register_summaries)
    resolved_count = sum(x["resolved"] for x in register_summaries)
    by_scope = {}
    for scope, counts in sorted(scopes.items()):
        by_scope[scope] = {key: counts.get(key, 0) for key in ("total", "open", "resolved")}
    summary = {
        "as_of": max(as_of_values) if as_of_values else None,
        "total": total,
        "open": open_count,
        "resolved": resolved_count,
        "by_status": dict(sorted(statuses.items())),
        "by_scope": by_scope,
        "registers": register_summaries,
        "archive_exact_event_receipts_checked": archive_receipts,
        "broadcast_caption_rechecks": caption_rechecks,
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
