"""Field-level, independently checked goal evidence for the December 14 snapshot."""
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

from .player_ledger_clips import clip_id

FIELDS = {"finishingAction": "ledgerFinishSource", "goalieTarget": "ledgerTargetSource",
          "shooterArchetype": "shooterArchetypeSource", "edgeArea": "edgeAreaSource"}
ARTIFACT = Path(__file__).resolve().parents[1] / "data" / "ledger-reviewed-snapshot-evidence-2026-12-14.json"
ACTOR_REJECTIONS = ARTIFACT.with_name("ledger-reviewed-snapshot-evidence-rejected-actor-2026-12-14.json")
LIVE_ARTIFACT = ARTIFACT.with_name("ledger-reviewed-live-evidence-2026-12-24.json")


def key(row):
    return tuple(str(row.get(k) or "") for k in ("gameId", "eventId", "shooterId", "goalieId"))


def valid_independent_recap(receipt):
    """Allow manually reviewed AP reporting carried by ESPN, not arbitrary media URLs."""
    provider_id = str(receipt.get("provider_game_id") or "")
    return (bool(re.fullmatch(r"[0-9]{9}", provider_id))
            and receipt.get("publisher") == "Associated Press"
            and receipt.get("source") == f"https://www.espn.com/nhl/recap?gameId={provider_id}"
            and bool(re.fullmatch(r"[0-9a-f]{64}", receipt.get("source_sha256") or ""))
            and bool(receipt.get("observation"))
            and receipt.get("disposition", "verified") == "verified")


def load(path=ARTIFACT):
    payload = json.loads(path.read_bytes())
    out = {}
    goals = set()
    events = list(payload["events"])
    if path == ARTIFACT:
        rejections = json.loads(ACTOR_REJECTIONS.read_bytes())
        if any(rejections.get(field) != payload.get(field) for field in ("season", "schema_version", "snapshot_as_of")):
            raise ValueError("Mismatched actor-rejection snapshot")
        if any(receipt.get("disposition") != "wrong_actor"
               for review in rejections["events"] for receipt in review["fields"].values()):
            raise ValueError("Actor-rejection register contains a positive claim")
        events.extend(rejections["events"])
    for review in events:
        event = key(review)
        if not all(event) or event[:2] in goals or not review.get("fields"):
            raise ValueError(f"Invalid or duplicate reviewed goal: {event}")
        goals.add(event[:2])
        if not re.fullmatch(r"[0-9a-f]{64}", review.get("nhl_play_by_play_sha256", "")):
            raise ValueError(f"Missing archive hash: {event}")
        for field, receipt in review["fields"].items():
            if (field not in FIELDS or not receipt.get("value")
                    or not re.fullmatch(r"[0-9a-f]{64}", receipt.get("source_sha256", ""))
                    or receipt.get("disposition", "verified") not in {"verified", "wrong_event", "wrong_actor"}
                    or (receipt.get("type") == "independent_recap"
                        and not valid_independent_recap(receipt))
                    or (receipt.get("disposition") == "wrong_event" and (
                        receipt.get("type") != "official_recap" or not receipt.get("observation")
                    )) or (receipt.get("disposition") == "wrong_actor" and (
                        field not in {"finishingAction", "shooterArchetype"}
                        or receipt.get("type") != "official_clip" or not clip_id(receipt.get("source"))
                        or not receipt.get("observation")
                        or not re.fullmatch(r"[0-9a-f]{64}", receipt.get("review_replay_sha256", ""))
                    ))):
                raise ValueError(f"Invalid field provenance: {event}/{field}")
        out[event] = review
    return out


def enrich(row, index, *, credited_source=None):
    review = index.get(key(row))
    if not review or row.get("emptyNet") is not False:
        return row
    if any(row.get(k) != review[k] for k in ("date", "period", "timeInPeriod", "officialShotType")):
        return row
    url = "https://api-web.nhle.com/v1/gamecenter/" + str(review["gameId"]) + "/play-by-play"
    if (row.get("official_source") or credited_source or row.get("source")) != url:
        return row
    for k, receipt in review["fields"].items():
        if k not in FIELDS:
            continue
        source = receipt["source"]
        link = urlsplit(source)
        if receipt["type"] == "independent_recap":
            if not valid_independent_recap(receipt):
                continue
        else:
            if link.scheme != "https" or link.hostname not in {"www.nhl.com", "nhl.com"} or link.username or link.password:
                continue
            if receipt["type"] == "official_clip":
                if not clip_id(source) or clip_id(source) != clip_id(row.get("clip")):
                    continue
            elif receipt["type"] != "official_recap" or "/news/" not in link.path:
                continue
        existing = row.get(k)
        if receipt.get("disposition") in {"wrong_event", "wrong_actor"}:
            # Remove only the audited legacy value attached to this exact
            # source. Independent evidence can still populate the field.
            field_source = row.get(FIELDS[k])
            if (existing == receipt["value"]
                    and (field_source or row.get("annotation_source")) == source):
                row.setdefault("ledgerRejectedLegacyFields", {})[k] = {
                    "value": existing, "source": source, "reason": receipt["observation"],
                }
                row.pop(k)
                row.pop(FIELDS[k], None)
            continue
        if row.get(FIELDS[k]) or (existing and existing != receipt["value"]):
            continue
        row[k] = receipt["value"]
        row[FIELDS[k]] = source
    return row


def _instant(value):
    result = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if result.tzinfo is None:
        raise ValueError("Reviewed evidence requires a timezone-aware timestamp")
    return result


def load_live(path=LIVE_ARTIFACT, *, as_of=None):
    """Load separately dated reviewed additions without rewriting the frozen archive."""
    if not path.is_file():
        return {}
    payload = json.loads(path.read_bytes())
    if payload.get("schema_version") != 1 or payload.get("season") != "20262027":
        raise ValueError("Invalid live Ledger review season/schema")
    published = _instant(payload["snapshot_as_of"])
    cutoff = _instant(as_of) if as_of else datetime.now(timezone.utc)
    if published > cutoff:
        return {}
    index = load(path)
    for event, row in index.items():
        if not event[0].startswith("202602") or set(row["fields"]) != {"shooterArchetype"}:
            raise ValueError(f"Unexpected incremental review scope: {event}")
        receipt = row["fields"]["shooterArchetype"]
        if (receipt.get("disposition", "verified") != "verified"
                or receipt.get("type") not in {"official_clip", "official_recap"}
                or not _instant(receipt["source_published_at"]) <= _instant(receipt["observed_at"]) <= published):
            raise ValueError(f"Unverified incremental evidence chronology: {event}")
        row["review_published_at"] = payload["snapshot_as_of"]
    return index



def load_live_all(directory=LIVE_ARTIFACT.parent, *, as_of=None):
    """Combine immutable, dated supplemental reviews without retimestamping them."""
    out = {}
    goals = set()
    for path in sorted(directory.glob("ledger-reviewed-live-evidence-*.json")):
        if not re.fullmatch(r"ledger-reviewed-live-evidence-\d{4}-\d{2}-\d{2}\.json", path.name):
            continue
        for event, row in load_live(path, as_of=as_of).items():
            if event[:2] in goals:
                raise ValueError(f"Duplicate reviewed goal across dated batches: {event}")
            goals.add(event[:2])
            out[event] = row
    return out


def enrich_live(row, index, *, credited_source=None):
    """Preserve original facts, and date only the newly confirmed archetype field."""
    review = index.get(key(row))
    if not review:
        return row
    if any(flag.get("field") == "shooterArchetype" and flag.get("resolved") is not True
           for flag in [*(row.get("field_reviews") or []), *(row.get("field_conflicts") or [])]):
        return row
    receipt = review["fields"]["shooterArchetype"]
    was_sourced = bool(row.get("shooterArchetypeSource"))
    enrich(row, index, credited_source=credited_source)
    if (not was_sourced and row.get("shooterArchetype") == receipt["value"]
            and row.get("shooterArchetypeSource") == receipt["source"]):
        row["shooterArchetypePublishedAt"] = review["review_published_at"]
    return row
