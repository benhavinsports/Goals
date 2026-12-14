"""Supplement public player cards from official, event-matched season recaps."""
from unrestricted.nhl_recap_evidence import collect_annotations

FIELDS = (
    "shooterArchetype", "shooterArchetypeSource", "edgeArea", "edgeAreaSource",
    "goalieTarget", "finishingAction",
)


def event_key(row):
    return tuple(str(row.get(k) or "") for k in ("gameId", "eventId", "shooterId", "goalieId"))


def collect(official, collector=collect_annotations):
    normalized = []
    for events in official["skaters"].values():
        for row in events:
            names = (row.get("shooterName") or "").split()
            if len(names) >= 2:
                normalized.append({**row, "scorer_last_name": row.get("shooterLastName") or " ".join(names[1:]),
                                   "time_in_period": row.get("timeInPeriod")})
    games = official["games"]
    rows, errors = collector(games, normalized, workers=10)
    enrichments = {event_key(row): row for row in rows if all(event_key(row))
                   and any(row.get(k) for k in FIELDS)}
    coverage = {"games_reviewed": len(games) - len(errors), "games_unavailable": len(errors),
                "sourced_event_records": len(enrichments)}
    return enrichments, coverage


def enrich(row, by_event):
    """Only add missing fields. Never replace a curated scouting observation."""
    receipt = by_event.get(event_key(row))
    if not receipt or not receipt.get("source"):
        return row
    # Keep semantic value and its source together; disagreement is not proof.
    for field, source_field in (("shooterArchetype", "shooterArchetypeSource"),
                                ("edgeArea", "edgeAreaSource"),
                                ("goalieTarget", "ledgerTargetSource"),
                                ("finishingAction", "ledgerFinishSource")):
        if not receipt.get(field) or row.get(field):
            continue
        if field == "finishingAction" and row.get("goalieTarget") and receipt.get("goalieTarget") not in (None, row["goalieTarget"]):
            continue
        row[field] = receipt[field]
        row[source_field] = receipt.get(source_field) or receipt["source"]
    return row
