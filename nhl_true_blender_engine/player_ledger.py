"""Build a single read-only player-card ledger from the established profile sources.

This module joins records by stable NHL player ID. It does not infer missing fields,
rank players, select a Core, or alter any Blender gate.
"""
from .ledger_moneypuck_events import attach as attach_moneypuck_goals, publish_scouting_archetypes
from .player_ledger_clips import clip_id, index as clip_index
from .player_ledger_recaps import collect as collect_recaps, enrich as enrich_recap
from .player_ledger_snapshot_review import (enrich as enrich_snapshot_review, load as load_snapshot_review,
                                            enrich_live, load_live_all, publish_reviewed_live_fields)
from .player_ledger_conflicts import attach as attach_field_reviews, index as index_field_reviews
from .player_ledger_resolutions import load_resolutions, apply_to_groups
from .player_ledger_supersessions import load_corrections,apply_corrections,apply_scouting_corrections
import argparse
import hashlib
import json
import re
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from urllib.request import Request, urlopen
from .player_ledger_official import collect, summarize, name, get
from unrestricted.g2_edge_research import collect as collect_skater_edge

# Verified NHL directory name fallbacks for IDs with blank names in the permanent snapshot.
KNOWN_NHL_NAMES = {
    "8482123": "Drew Commesso",
    "8482178": "Ian Moore",
    "8483833": "Atley Calvert",
}
from datetime import datetime, timezone


def read_json(path, required=True):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError:
        if required:
            raise
        return {}


def merge_clip_bundles(*bundles):
    """Merge exact-event clip annotations; earlier curated sources keep priority."""
    merged = {}
    for bundle in bundles:
        for row in (bundle or {}).get("annotations", []) or []:
            key = tuple(str(row.get(k) or "") for k in ("gameId", "eventId", "shooterId", "goalieId"))
            if not all(key[:3]):
                continue
            target = merged.setdefault(key, {})
            for field, value in row.items():
                if value not in (None, "", [], {}) and field not in target:
                    target[field] = value
    return {"annotations": list(merged.values())}

def official_player_name(player_id):
    """Resolve a display name from the NHL public player landing endpoint."""
    url = f"https://api-web.nhle.com/v1/player/{player_id}/landing"
    try:
        request = Request(url, headers={"User-Agent": "NHL-True-Blender-Player-Ledger/1.0"})
        with urlopen(request, timeout=12) as response:
            payload = json.loads(response.read().decode("utf-8"))
        first, last = payload.get("firstName"), payload.get("lastName")
        if isinstance(first, dict): first = first.get("default") or next(iter(first.values()), "")
        if isinstance(last, dict): last = last.get("default") or next(iter(last.values()), "")
        name = " ".join(str(part).strip() for part in (first, last) if part).strip()
        return name or None
    except Exception:
        return None

def ledger_event_key(row):
    return tuple(str(row.get(field) or "") for field in ("gameId", "eventId"))


def matches_official_identity(row, credited):
    """A stale scorer/goalie or a different clock cannot relabel a credited goal."""
    if not credited:
        return True
    for field in ("shooterId", "goalieId", "date", "period", "timeInPeriod", "emptyNet"):
        if field in row and row[field] not in (None, ""):
            if str(row[field]) != str(credited.get(field)):
                return False
    return True


def archived_identity_receipts(payload):
    """Use only exact-ID official identity records; never infer a club from history."""
    indexed = {}
    for row in payload.get("records", []):
        pid = str(row.get("playerId") or "")
        if (not pid.isdecimal() or row.get("source") != f"https://api-web.nhle.com/v1/player/{pid}/landing"
                or row.get("positionCode") not in ("C", "L", "R", "D", "G")
                or not re.fullmatch(r"[0-9a-f]{64}", row.get("raw_sha256", ""))):
            continue
        indexed[pid] = row
    return indexed


def archived_display_name(row):
    label = row.get("verifiedDisplayName")
    return label.strip() if isinstance(label, str) and label.strip() and any(c.isalpha() for c in label) else None


def edge_recovery_status(player_id, scouting, audit, recovery=None, day=None):
    """Expose the exact EDGE collection outcome; never invent missing zone data."""
    profile = (scouting.get("skaters", {}) or {}).get(str(player_id), {}).get("edge", {}) or {}
    if profile.get("areas"):
        return {"status": "AVAILABLE", "source": profile.get("source"), "reason": None}
    recovery = recovery or {}
    sample = recovery.get("verifiedRegularSeasonShotSample") or {}
    day = day or datetime.now(timezone.utc).date().isoformat()
    edge_url = (audit.get("source") or "").replace("{playerId}", str(player_id))
    # A verified zero-shot sample is a source observation, not fabricated
    # zone values or a claim the player never appeared. Expire daily.
    if (recovery.get("source") == f"https://api-web.nhle.com/v1/player/{player_id}/landing"
            and str(recovery.get("retrieved_at") or "")[:10] == day
            and f"/{sample.get('season')}/2" in edge_url
            and type(sample.get("shots_on_goal")) is int and sample["shots_on_goal"] == 0
            and type(sample.get("games")) is int and sample["games"] > 0):
        return {
            "status": "NO_SHOTS_ON_GOAL_IN_VERIFIED_SAMPLE",
            "source": edge_url,
            "verification_source": recovery["source"],
            "observed_at": recovery["retrieved_at"],
            "reason": f"The official NHL regular-season sample has {sample['games']} appearances and no shots on goal. There is no shot-origin sample to chart; no EDGE zone values were inferred.",
        }
    no_tracking = (audit.get("no_current_season_tracking") or {}).get(str(player_id))
    if no_tracking:
        return {
            "status": "NO_CURRENT_SEASON_TRACKING_DATA",
            "source": (profile.get("source") or audit.get("source", "")).replace("{playerId}", str(player_id)),
            "verification_source": no_tracking,
            "reason": "Official NHL current-season game log contains no NHL appearances.",
        }
    failure = (audit.get("failed") or {}).get(str(player_id))
    if failure:
        return {
            "status": "UNAVAILABLE_PENDING_VERIFICATION",
            "source": (audit.get("source") or "").replace("{playerId}", str(player_id)),
            "reason": str(failure),
        }
    return {"status": "NOT_COLLECTED", "source": None, "reason": None}


def attach_matching_mirror_receipt(groups, official_by_key):
    """Copy an NHL field receipt only across the same credited goal and value."""
    sources = {"finishingAction": "ledgerFinishSource", "goalieTarget": "ledgerTargetSource",
               "edgeArea": "edgeAreaSource", "shooterArchetype": "shooterArchetypeSource"}
    shooters = {ledger_event_key(e): e for c in groups["skaters"].values()
                for e in c["joined_goal_events"]}
    for card in groups["goalies"].values():
        for goalie in card["joined_goal_events"]:
            key = ledger_event_key(goalie)
            official = official_by_key.get(key)
            shooter = shooters.get(key)
            if not official or official.get("emptyNet") is not False or shooter is None:
                continue
            identity = ("shooterId", "goalieId", "date", "period", "timeInPeriod", "officialShotType")
            if any(str(official.get(f) or "") != str(e.get(f) or "") or official.get(f) is None
                   for f in identity for e in (shooter, goalie)):
                continue
            for field, source_field in sources.items():
                if not shooter.get(field) or shooter.get(field) != goalie.get(field):
                    continue
                for src, dst in ((shooter, goalie), (goalie, shooter)):
                    receipt = src.get(source_field)
                    if (not dst.get(source_field) and isinstance(receipt, str)
                            and re.match(r"https://(?:(?:www\.)?nhl\.com/(?:[^/]+/)*(?:news|video)/|api-web\.nhle\.com/v1/gamecenter/)", receipt)):
                        dst[source_field] = receipt


def prior_ledger_inputs(prior, scouting):
    """Read historical evidence from the last consolidated Ledger, not a seed file."""
    if prior.get("schema_version") != 1 or not all(prior.get(g) for g in ("goalies", "skaters")):
        raise ValueError("Missing complete prior player Ledger")
    permanent = {"version": "consolidated-ledger-baseline",
                 "as_of": prior["as_of"], "coverage": prior.get("coverage", {}),
                 "goalies": {}, "skaters": {}}
    # The latest scouting observations take priority over the same prior event.
    # Keep older receipts where the new collector omitted them.
    for group, event_field in (("goalies", "concessions"), ("skaters", "goals")):
        fresh = scouting.setdefault(group, {})
        for pid, card in prior[group].items():
            if str(card.get("player_id")) != pid:
                raise ValueError(f"Invalid prior Ledger card identity: {group}/{pid}")
            permanent[group][pid] = dict(card.get("permanent") or {})
            old = card.get("scouting") or {}
            new = fresh.get(pid) or {}
            merged = dict(old)
            merged.update({k: v for k, v in new.items() if v not in (None, "", [], {})})
            events = {}
            for row in [*(old.get(event_field) or []), *(new.get(event_field) or [])]:
                key = tuple(str(row.get(k) or "") for k in ("gameId", "eventId", "shooterId", "goalieId"))
                if all(key[:3]):
                    events[key] = row
            merged[event_field] = list(events.values())
            if group == "skaters":
                receipts = {}
                for row in [*(old.get("hands") or []), *(new.get("hands") or [])]:
                    receipts[json.dumps(row, sort_keys=True)] = row
                merged["hands"] = list(receipts.values())
            fresh[pid] = merged
    return permanent, scouting


def preserve_unchanged_scouting_timestamps(prior, scouting, publication_time):
    """Never give new or modified evidence an earlier availability time."""
    from collections import defaultdict
    def timestamp(value):
        try:
            t=datetime.fromisoformat(value.replace("Z","+00:00"))
            return t if t.tzinfo else None
        except (ValueError,AttributeError,TypeError):
            return None
    limit=timestamp(publication_time)
    prior_time=timestamp(prior.get("generated_at"))
    if not limit or not prior_time or prior_time>limit:
        return []
    def key(row):
        return tuple(str(row.get(k) or "") for k in ("gameId","eventId","shooterId","goalieId","date"))
    def without_stamp(row):
        return {k:v for k,v in row.items() if k!="published_at"}
    changes=[]
    for role,view,owner_index in (("skaters","goals",2),("goalies","concessions",3)):
        old=defaultdict(list)
        new=defaultdict(list)
        for pid,card in prior.get(role,{}).items():
            for row in (card.get("scouting") or {}).get(view,[]):
                old[key(row)].append((str(pid),row))
        for pid,card in scouting.get(role,{}).items():
            for row in card.get(view,[]):
                new[key(row)].append((str(pid),row))
        for k,rows in new.items():
            previous=old.get(k,[])
            if not all(k) or len(rows)!=1 or len(previous)!=1: continue
            old_pid,old_row=previous[0]
            pid,row=rows[0]
            if old_pid!=pid or pid!=k[owner_index]: continue
            a,b=timestamp(old_row.get("published_at")),timestamp(row.get("published_at"))
            if not a or not b or not a<=prior_time<b<=limit: continue
            if without_stamp(old_row)!=without_stamp(row): continue
            changes.append({"role":role,"owner":pid,"key":k,"before":row["published_at"],"after":old_row["published_at"]})
            row["published_at"]=old_row["published_at"]
    return changes


def verify_prior_retention(prior, result):
    """Refuse to publish a refresh that silently drops retained cards or goals."""
    for group in ("goalies", "skaters"):
        missing = set(prior[group]) - set(result[group])
        if missing:
            raise ValueError(f"Prior {group} missing from refresh: {sorted(missing)}")
        for pid, card in prior[group].items():
            if card.get("permanent") != result[group][pid].get("permanent"):
                raise ValueError(f"Historical profile changed during refresh: {group}/{pid}")
    for field in ("official_goal_events", "joined_goal_events"):
        before = {ledger_event_key(e) for card in prior["skaters"].values()
                  for e in card.get(field, []) if all(ledger_event_key(e))}
        after = {ledger_event_key(e) for card in result["skaters"].values()
                 for e in card.get(field, []) if all(ledger_event_key(e))}
        if before - after:
            raise ValueError(f"Previously retained credited events missing from {field}: {len(before - after)}")
    return {"prior_as_of": prior["as_of"], "retained_goalies": len(prior["goalies"]),
            "retained_skaters": len(prior["skaters"]), "status": "pass"}


def build(permanent, master, scouting, annotations, official=None, context=None, conflicts=None, prior=None):
    prior = prior or {}
    official = official or {}
    context = context or {}
    conflict_index, conflict_summary = index_field_reviews(conflicts or {})
    identities = dict(official.get("players", {}))
    hands = dict(official.get("hands", {}))
    identity_receipts = archived_identity_receipts(official.get("archived_profile_identities", {}))
    annotation_rows = annotations.get("annotations", []) if isinstance(annotations, dict) else []
    official_by_key = {ledger_event_key(row): row for events in official.get("skaters", {}).values()
                       for row in events if all(ledger_event_key(row))}
    annotation_rows = [row for row in annotation_rows
                       if matches_official_identity(row, official_by_key.get(ledger_event_key(row)))]
    by_shooter, by_goalie = {}, {}
    for row in annotation_rows:
        shooter = str(row.get("shooterId") or "")
        goalie = str(row.get("goalieId") or "")
        if shooter:
            by_shooter.setdefault(shooter, []).append(row)
        if goalie:
            by_goalie.setdefault(goalie, []).append(row)

    # Resolve names for profiles that exist only in historical scouting evidence.
    # This enriches display identity only; it cannot change any gate evidence.
    unresolved_ids = set()
    for kind in ("goalies", "skaters"):
        permanent_rows = permanent.get(kind, {}) or {}
        master_rows = (master.get(kind, {}) or {}).get("players", {}) or {}
        scouting_rows = scouting.get(kind, {}) or {}
        all_ids = set(map(str, permanent_rows)) | set(map(str, master_rows)) | set(map(str, scouting_rows))
        for pid in all_ids:
            base, money, scout = permanent_rows.get(pid, {}), master_rows.get(pid, {}), scouting_rows.get(pid, {})
            if not (base.get("name") or money.get("name") or scout.get("name") or name(identities.get(pid, {})) or KNOWN_NHL_NAMES.get(pid) or archived_display_name(identity_receipts.get(pid, {}))):
                unresolved_ids.add(pid)
    unresolved_ids = sorted(unresolved_ids)
    with ThreadPoolExecutor(max_workers=12) as pool:
        official_names = dict(zip(unresolved_ids, pool.map(official_player_name, unresolved_ids)))

    active_ids = {kind: set((master.get(kind, {}) or {}).get("players", {})) for kind in ("goalies", "skaters")}
    def recover_identity(pid):
        try:
            return pid, get(f"/player/{pid}/landing")
        except Exception:
            return pid, {}
    with ThreadPoolExecutor(max_workers=12) as pool:
        for pid, row in pool.map(recover_identity, sorted(active_ids["skaters"] - hands.keys())):
            if row:
                identities.setdefault(pid, row)
                if row.get("shootsCatches") in {"L", "R"}:
                    hands[pid] = (row["shootsCatches"], f"https://api-web.nhle.com/v1/player/{pid}/landing")
    day = datetime.now(timezone.utc).date().isoformat()
    def fetch(url):
        return get(url.split("/v1", 1)[1])
    missing_edge = [pid for pid in sorted(active_ids["skaters"]) if not scouting.get("skaters", {}).get(pid, {}).get("edge", {}).get("areas")]
    recovered, edge_audit = collect_skater_edge([{"player_id": pid} for pid in missing_edge], day, fetch=fetch, workers=12)
    for pid, profile in recovered.items():
        scouting.setdefault("skaters", {}).setdefault(pid, {})["edge"] = profile
    groups = {}
    for kind in ("goalies", "skaters"):
        permanent_rows = permanent.get(kind, {}) or {}
        master_group = master.get(kind, {}) or {}
        master_rows = master_group.get("players", {}) or {}
        scouting_rows = scouting.get(kind, {}) or {}
        context_rows = (context.get(kind, {}) or {})
        roster_ids = {pid for pid, identity in identities.items()
                      if identity.get("positionCode") and (identity["positionCode"] == "G") == (kind == "goalies")}
        # Keep named, official identity-only records even if they age out of
        # native scouting artifacts. The archival row cannot create current
        # roster membership, team assignments, or credited goals.
        archived_ids = {pid for pid, row in identity_receipts.items()
                        if archived_display_name(row) and (row["positionCode"] == "G") == (kind == "goalies")}
        ids = sorted(roster_ids | archived_ids | set(map(str, permanent_rows)) | set(map(str, master_rows)) | set(map(str, scouting_rows)) | set(official.get(kind, {})) | set(by_goalie if kind == "goalies" else by_shooter))
        cards = {}
        for pid in ids:
            base = permanent_rows.get(pid, {})
            previous = prior.get(kind, {}).get(pid, {})
            money = master_rows.get(pid, {})
            scout = scouting_rows.get(pid, {})
            dated_context = context_rows.get(pid, {}) or {}
            roster_history = official.get("roster_history", {}).get(pid, []) or []
            actual_usage = [row for row in official.get("game_usage", {}).get(pid, [])
                            if row.get("role") == ("goalie" if kind == "goalies" else "skater")]
            lineup_observations = dated_context.get("lineup_observations", []) or []
            deployment_observations = dated_context.get("deployment_observations", []) or []
            goalie_start_observations = dated_context.get("goalie_start_observations", []) or []
            teams = money.get("teams") or ([base.get("team")] if base.get("team") else [])
            identity = identities.get(pid, {})
            recovery = identity_receipts.get(pid) or previous.get("profile_identity_evidence") or {}
            if recovery and (recovery["positionCode"] == "G") != (kind == "goalies"):
                recovery = {}
            official_name = name(identity)
            official_rows = [attach_field_reviews(enrich_recap(dict(row), official.get("recap_annotations", {})), conflict_index)
                             for row in official.get(kind, {}).get(pid, [])]
            position = base.get("position") or money.get("position") or scout.get("position") or identity.get("positionCode") or recovery.get("positionCode") or previous.get("position") or ("G" if kind == "goalies" else None)
            display_name = base.get("name") or money.get("name") or scout.get("name") or official_name or official_names.get(pid) or KNOWN_NHL_NAMES.get(pid) or archived_display_name(recovery)
            name_source = "permanent_profile" if base.get("name") else ("moneypuck" if money.get("name") else ("scouting" if scout.get("name") else ("nhl_official_api" if official_name or official_names.get(pid) else ("verified_nhl_directory" if pid in KNOWN_NHL_NAMES else (recovery["source"] if archived_display_name(recovery) else "unresolved")))))
            # Correct explicitly audited character loss on the public display
            # only. Keep the original source payloads and matching IDs intact.
            archived_name = archived_display_name(recovery)
            compared_name = recovery.get("replacesAsciiDamagedDisplayName")
            if (archived_name and compared_name and display_name == compared_name
                    and archived_name != compared_name
                    and archived_name.encode("ascii", "ignore").decode() == compared_name
                    and (recovery["positionCode"] == "G") == (kind == "goalies")):
                display_name, name_source = archived_name, recovery["source"]
            if not display_name and previous.get("name_source") not in (None, "unresolved"):
                display_name, name_source = previous.get("name"), previous.get("name_source")
            event_index = {}
            # Carry forward only prior goal receipts that still match official credit.
            previous_events = [e for e in previous.get("joined_goal_events", [])
                               if official_by_key.get(ledger_event_key(e))
                               and matches_official_identity(e, official_by_key[ledger_event_key(e)])]
            for event in previous_events + official_rows + scout.get("goals" if kind == "skaters" else "concessions", []) + (by_shooter if kind == "skaters" else by_goalie).get(pid, []):
                key = ledger_event_key(event)
                credited = official_by_key.get(key)
                role_field = "shooterId" if kind == "skaters" else "goalieId"
                if credited and str(credited.get(role_field) or "") != pid:
                    continue
                if all(key) and matches_official_identity(event, credited):
                    event_index.setdefault(key, {}).update({k:v for k,v in event.items() if v not in (None, "", [], {})})
            official_keys = {(str(e["gameId"]), str(e["eventId"])): e for e in official_rows}
            for key, event in event_index.items():
                if key in official_keys:
                    official_row = official_keys[key]
                    if all(str(official_row.get(k) or "") == str(event.get(k) or "") for k in ("shooterId", "goalieId")):
                        # The official shot label can be corrected after the archival
                        # scouting snapshot. Preserve newer NHL PBP metadata for the exact
                        # credited event; keep independent provider labels and finish evidence.
                        if official_row.get("officialShotType"):
                            event["officialShotType"] = official_row["officialShotType"]
                        enrich_recap(event, official.get("recap_annotations", {}))
                        clip = official.get("clip_annotations", {}).get(
                            tuple(str(official_row.get(k) or "") for k in ("gameId", "eventId", "shooterId", "goalieId")))
                        if clip and clip_id(official_row.get("clip")) and clip_id(clip.get("source")) == clip_id(official_row["clip"]):
                            enrich_recap(event, {tuple(str(official_row.get(k) or "") for k in ("gameId", "eventId", "shooterId", "goalieId")): clip})
                        # A merged annotation can replace the generic source.
                        # Keep using the exact joined PBP record for verification.
                        enrich_snapshot_review(
                            event, official.get("snapshot_review", {}),
                            credited_source=official_row.get("official_source") or official_row.get("source"),
                        )
                        attach_field_reviews(event, conflict_index)
                        enrich_live(event, official.get("live_snapshot_review", {}),
                                    credited_source=official_row.get("official_source") or official_row.get("source"))
                        apply_corrections(event, official.get("source_corrections", {}), credited_source=official_row.get("official_source") or official_row.get("source"))
            # The raw official and joined displays must agree on which exact
            # historical receipts were rejected, even without scouting fields.
            for event in official_rows:
                enrich_snapshot_review(event, official.get("snapshot_review", {}))
                enrich_live(event, official.get("live_snapshot_review", {}))
                apply_corrections(event, official.get("source_corrections", {}))
            joined_events = list(event_index.values())
            hand_receipt = hands.get(pid)
            if not hand_receipt and recovery.get("shootsCatches") in ("L", "R"):
                hand_receipt = (recovery["shootsCatches"], recovery["source"])
            if not hand_receipt and (previous.get("official_handedness") or {}).get("source"):
                old_hand = previous["official_handedness"]
                if old_hand.get("hand") in ("L", "R"):
                    hand_receipt = (old_hand["hand"], old_hand["source"])
            coverage = {
                "identity": bool(display_name),
                "position": bool(position),
                "handedness": bool(hand_receipt or base.get("shooting_hand") or scout.get("hands")),
                "edge_zones": bool(scout.get("edge", {}).get("areas") or base.get("latest_goalie_edge_zone_profile")),
                "credited_events": len(joined_events),
                "documented_archetype_events": sum(bool(e.get("shooterArchetype") and e.get("shooterArchetypeSource")) for e in joined_events),
                "documented_finishing_events": sum(bool(e.get("finishingAction")) for e in joined_events),
                "documented_net_entry_events": sum(bool(e.get("goalieTarget")) for e in joined_events),
                "lineup_observations": len(lineup_observations),
                "deployment_observations": len(deployment_observations),
                "goalie_start_observations": len(goalie_start_observations),
                "official_roster_history": len(roster_history),
                "official_game_usage": len(actual_usage),
                "field_reviews": sum(len(e.get("field_reviews", [])) for e in joined_events),
                "open_field_conflicts": sum(len(e.get("field_conflicts", [])) for e in joined_events),
            }
            cards[pid] = {
                "active_season_profile": pid in active_ids[kind],
                "field_coverage": coverage,
                "joined_goal_events": joined_events,
                "lineup_observations": lineup_observations,
                "deployment_observations": deployment_observations,
                "goalie_start_observations": goalie_start_observations,
                "official_roster_history": roster_history,
                "official_game_usage": actual_usage,
                "edge_recovery_status": edge_recovery_status(pid, scouting, edge_audit, recovery, day) if kind == "skaters" else None,
                "player_id": pid,
                "name": display_name or ("Name not present in source · " + pid),
                "name_source": name_source,
                "team": base.get("team") or (teams[0] if teams else identity.get("team")),
                "teams": teams,
                "position": position,
                "official_handedness": {"hand": hand_receipt[0], "source": hand_receipt[1]} if hand_receipt else None,
                "profile_identity_evidence": recovery or None,
                "official_goal_events": official_rows,
                "official_event_summary": summarize(official_rows),
                "permanent": base,
                "moneypuck": money,
                "scouting": scout,
                "scorer_archetype_annotations": by_shooter.get(pid, []) if kind == "skaters" else [],
                "scorer_annotations_against": by_goalie.get(pid, []) if kind == "goalies" else [],
            }
        groups[kind] = cards

    attach_matching_mirror_receipt(groups, official_by_key)

    generated = datetime.now(timezone.utc).isoformat()
    conflict_summary = apply_to_groups(groups, official.get("dated_resolutions", []), official.get("live_snapshot_review", {}), conflict_summary, as_of=generated)
    stamps = [str(x) for x in (
        permanent.get("as_of"), master.get("observed_at"), scouting.get("as_of"), annotations.get("as_of")
    ) if x]
    return {
        "schema_version": 1,
        "generated_at": generated,
        "as_of": max(stamps) if stamps else generated,
        "date": scouting.get("date") or permanent.get("as_of"),
        "title": "NHL Blender Complete Player Card Ledger",
        "purpose": "Unified read-only player reference. It does not select players or change Blender gates.",
        "coverage": permanent.get("coverage", {}),
        "official_season_coverage": official.get("coverage"),
        "official_game_usage_coverage": official.get("game_usage_coverage"),
        "season_recap_coverage": official.get("recap_coverage"),
        "goal_clip_coverage": official.get("clip_coverage"),
        "goal_clip_review_queue_coverage": official.get("clip_review_queue_coverage"),
        "skater_edge_recovery_audit": edge_audit,
        "source_inventory": {
            "permanent_profiles_version": permanent.get("version"),
            "permanent_profiles_as_of": permanent.get("as_of"),
            "moneypuck_observed_at": master.get("observed_at"),
            "moneypuck_source": master.get("source"),
            "moneypuck_sha256": {
                kind: (master.get(kind, {}) or {}).get("sha256") for kind in ("goalies", "skaters")
            },
            "moneypuck_columns": {
                kind: (master.get(kind, {}) or {}).get("source_columns", []) for kind in ("goalies", "skaters")
            },
            "scouting_as_of": scouting.get("as_of"),
            "scouting_date": scouting.get("date"),
            "scorer_annotations_as_of": annotations.get("as_of"),
            "scorer_annotations_method": annotations.get("method"),
            "dated_player_context_as_of": context.get("as_of"),
            "dated_player_context_source_artifacts": context.get("source_artifact_count", 0),
            "dated_player_context_source_snapshots": context.get("source_snapshot_count", 0),
            "field_review_register_as_of": conflict_summary.get("as_of"),
            "goal_clip_review_queue_coverage": official.get("clip_review_queue_coverage"),
        },
        "counts": {
            "goalies": len(groups["goalies"]),
            "skaters": len(groups["skaters"]),
            "named_goalies": sum(c["name_source"] != "unresolved" for c in groups["goalies"].values()),
            "named_skaters": sum(c["name_source"] != "unresolved" for c in groups["skaters"].values()),
            "unresolved_names": sum(c["name_source"] == "unresolved" for group in groups.values() for c in group.values()),
            "scorer_archetype_annotations": len(annotation_rows),
            "goalies_with_edge_profiles": sum(
                bool(c["permanent"].get("latest_goalie_edge_zone_profile") or c["scouting"].get("edge", {}).get("areas"))
                for c in groups["goalies"].values()
            ),
            "skaters_with_handedness": sum(
                bool(c["permanent"].get("shooting_hand") or c["scouting"].get("hands") or c["official_handedness"])
                for c in groups["skaters"].values()
            ),
            "skaters_with_edge_profiles": sum(
                bool((c.get("scouting") or {}).get("edge", {}).get("areas"))
                for c in groups["skaters"].values()
            ),
            "skaters_with_unavailable_edge_profiles": sum(
                (c.get("edge_recovery_status") or {}).get("status") == "UNAVAILABLE_PENDING_VERIFICATION"
                for c in groups["skaters"].values()
            ),
            "skaters_with_dated_lineup": sum(bool(c["lineup_observations"]) for c in groups["skaters"].values()),
            "skaters_with_dated_deployment": sum(bool(c["deployment_observations"]) for c in groups["skaters"].values()),
            "goalies_with_dated_starts": sum(bool(c["goalie_start_observations"]) for c in groups["goalies"].values()),
            "goalies_with_actual_boxscore_starts": sum(
                any(row.get("role") == "goalie" and row.get("starter") is True
                    for row in c.get("official_game_usage", []))
                for c in groups["goalies"].values()
            ),
            "field_reviews": conflict_summary.get("total", 0),
            "open_field_conflicts": conflict_summary.get("open", 0),
        },
        "field_review_summary": conflict_summary,
        "goalies": groups["goalies"],
        "skaters": groups["skaters"],
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--prior-ledger", required=True, type=Path)
    parser.add_argument("--prior-coverage", required=True, type=Path)
    parser.add_argument("--master", default="site/data/master-ledger.json")
    parser.add_argument("--scouting", default="site/data/scouting-ledger.json")
    parser.add_argument("--annotations", default="data/scorer-archetype-annotations-2026-12-13.json")
    parser.add_argument("--goal-clips", default="data/ledger-goal-clip-evidence-2026-27.json")
    parser.add_argument("--goal-clips-extra", default=None)
    parser.add_argument("--identity-receipts", default="data/ledger-official-player-identity-recovery.json")
    parser.add_argument("--context", default="site/data/ledger-player-context.json")
    parser.add_argument("--conflicts", default="data/ledger-dec14-conflict-register.json")
    parser.add_argument("--live-conflicts", default="data/ledger-live-conflict-register-2026-12-15.json")
    parser.add_argument("--season-recaps", action="store_true")
    parser.add_argument("--moneypuck-event-shots", default=None)
    parser.add_argument("--publish-moneypuck-scouting", action="store_true")
    parser.add_argument("--output", default="site/data/player-ledger.json")
    args = parser.parse_args()
    prior_raw = args.prior_ledger.read_bytes()
    prior_hash = hashlib.sha256(prior_raw).hexdigest()
    prior = json.loads(prior_raw)
    prior_audit = read_json(args.prior_coverage)
    if (prior_audit.get("input", {}).get("sha256") != prior_hash
            or prior_audit.get("technical_integrity") != "pass" or prior_audit.get("failures")):
        raise ValueError("Prior published Ledger does not match its passing audit receipt")
    master = read_json(args.master)
    official = collect(f'{master["season"]}{int(master["season"]) + 1}')
    if official["coverage"]["season"] == "20262027":
        official["snapshot_review"] = load_snapshot_review()
        official["live_snapshot_review"] = load_live_all()
        official["dated_resolutions"] = load_resolutions(as_of=datetime.now(timezone.utc).isoformat())
        official["source_corrections"] = load_corrections()
    official["archived_profile_identities"] = read_json(args.identity_receipts, required=False)
    clips = read_json(args.goal_clips, required=False)
    extra_clips = read_json(args.goal_clips_extra, required=False) if args.goal_clips_extra else {}
    if clips.get("season") == official["coverage"]["season"]:
        extra_valid = extra_clips if extra_clips.get("season") == official["coverage"]["season"] else {}
        merged_clips = merge_clip_bundles(clips, extra_valid)
        official["clip_annotations"] = clip_index(merged_clips)
        official["clip_coverage"] = clips.get("coverage")
        if extra_valid:
            official["clip_review_queue_coverage"] = extra_valid.get("coverage")
    if args.season_recaps:
        official["recap_annotations"], official["recap_coverage"] = collect_recaps(official)
        print("OFFICIAL SEASON RECAP AUDIT", json.dumps(official["recap_coverage"]))
    conflict_registers = [
        read_json(path, required=False)
        for path in (args.conflicts, args.live_conflicts)
    ]
    conflicts = {"registers": [register for register in conflict_registers if register and register.get("results")]}
    permanent, scouting = prior_ledger_inputs(prior, read_json(args.scouting))
    apply_scouting_corrections(scouting, official.get("source_corrections", {}))
    result = build(
        permanent,
        master,
        scouting,
        read_json(args.annotations, required=False),
        official,
        read_json(args.context, required=False),
        conflicts,
        prior=prior,
    )
    if args.moneypuck_event_shots:
        attach_moneypuck_goals(result, Path(args.moneypuck_event_shots).read_bytes(), int(master["season"]))
    if args.publish_moneypuck_scouting and args.moneypuck_event_shots:
        publish_reviewed_live_fields(result, scouting, official.get("live_snapshot_review", {}))
        count = publish_scouting_archetypes(result, scouting)
        apply_scouting_corrections(scouting, official.get("source_corrections", {}))
        preserve_unchanged_scouting_timestamps(prior, scouting, result["generated_at"])
        encoded = json.dumps(scouting, ensure_ascii=False, allow_nan=False, separators=(",", ":")) + "\n"
        if len(encoded.encode("utf-8")) > 32_000_000:
            raise ValueError("Scouting evidence exceeds the existing consumer size limit")
        Path(args.scouting).write_text(encoded, encoding="utf-8")
        print("MoneyPuck archetype events available to existing scouting lookup:", count)
    result["source_inventory"]["prior_published_ledger"] = {
        "source": "https://benhavinsports.github.io/Goals/data/player-ledger.json",
        "sha256": prior_hash, **verify_prior_retention(prior, result),
    }
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, ensure_ascii=False, allow_nan=False, separators=(",", ":")) + "\n", encoding="utf-8")
    audit = {}
    for kind in ("goalies", "skaters"):
        rows = [c for c in result[kind].values() if c["active_season_profile"]]
        audit[kind] = {"active": len(rows), "fields": {key: sum(bool(c["field_coverage"][key]) for c in rows) for key in ("identity", "position", "handedness", "edge_zones", "credited_events", "documented_archetype_events", "documented_finishing_events", "documented_net_entry_events")}}
    print("ACTIVE PLAYER FIELD AUDIT", json.dumps(audit))
    print(json.dumps({"output": str(output), "goalies": result["counts"]["goalies"],
                      "skaters": result["counts"]["skaters"],
                      "annotations": result["counts"]["scorer_archetype_annotations"],
                      "named_goalies": result["counts"]["named_goalies"],
                      "named_skaters": result["counts"]["named_skaters"],
                      "unresolved_names": result["counts"]["unresolved_names"],
                      "open_field_conflicts": result["counts"]["open_field_conflicts"],
                      "as_of": result["as_of"]}))


if __name__ == "__main__":
    main()
