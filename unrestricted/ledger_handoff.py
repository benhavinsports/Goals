"""Lookup-only handoff from saved records to the Unrestricted gates."""
from collections import defaultdict
import json
from pathlib import Path
try:
    from .permanent_gate_evidence import normalize_lane
    from .unrestricted_blender import utc_instant
    from nhl_true_blender_engine.player_ledger_clips import clip_id, index as clip_index
    from nhl_true_blender_engine.player_ledger_snapshot_review import FIELDS as REVIEW_FIELDS, enrich as enrich_snapshot_review, load as load_snapshot_review
except ImportError:
    from permanent_gate_evidence import normalize_lane
    from unrestricted_blender import utc_instant
    from nhl_true_blender_engine.player_ledger_clips import clip_id, index as clip_index
    from nhl_true_blender_engine.player_ledger_snapshot_review import FIELDS as REVIEW_FIELDS, enrich as enrich_snapshot_review, load as load_snapshot_review

from nhl_true_blender_engine.player_ledger_supersessions import load_corrections, apply_corrections
from nhl_true_blender_engine.player_ledger_resolutions import restore_prior_reviews


def label(value):
    return "_".join(str(value or "").lower().replace("-", " ").replace("_", " ").split())


def current(row, as_of):
    try:
        stamp = utc_instant(row.get("published_at") or row.get("as_of"))
        cutoff = (as_of if hasattr(as_of, "tzinfo") else utc_instant(as_of))
        if cutoff is not None and cutoff.utcoffset() is None:
            cutoff = None
        return bool(stamp and cutoff and stamp <= cutoff)
    except (AttributeError, TypeError, ValueError):
        return False


def available_review_fields(row, cutoff):
    """Exclude only explicitly newer reviewed field receipts from a dated copy."""
    result = row
    aliases = {"shooterArchetype":("shooter_archetype","shooter_archetype_source"),
               "edgeArea":("edge_area","edge_area_source","target_lane"),
               "finishingAction":("finishing_action",),
               "goalieTarget":("goalie_target",)}
    for field,source in REVIEW_FIELDS.items():
        stamp = row.get(field+"PublishedAt")
        if stamp and not current({"published_at":stamp},cutoff):
            if result is row:
                result = dict(row)
            for name in (field,source,field+"PublishedAt",*aliases.get(field,())):
                result.pop(name,None)
    superseded = row.get("ledgerFieldSupersessions") or {}
    visible = {f:r for f,r in superseded.items() if current({"published_at":r.get("published_at")},cutoff)}
    if visible != superseded:
        if result is row:result=dict(row)
        if visible:result["ledgerFieldSupersessions"]=visible
        else:result.pop("ledgerFieldSupersessions",None)
    return restore_prior_reviews(result,cutoff.isoformat() if hasattr(cutoff,"isoformat") else cutoff)


def event_key(row):
    return tuple(str(row.get(camel) or row.get(snake) or "") for camel, snake in (
        ("gameId", "game_id"), ("eventId", "event_id"),
        ("shooterId", "shooter_id"), ("goalieId", "goalie_id"),
    ))


def enrich_official_goal_events(events, as_of, root=None):
    """Apply the exact clip and reviewed-snapshot evidence used by the public Ledger.

    Only exact official credited-goal identities are joined. Existing values are
    never overwritten; disagreements are retained in the handoff audit.
    """
    base = Path(root) if root else Path(__file__).resolve().parents[1]
    clip_path = base / "data" / "ledger-goal-clip-evidence-2026-27.json"
    review_path = base / "data" / "ledger-reviewed-snapshot-evidence-2026-12-14.json"
    clip_bundle = json.loads(clip_path.read_text(encoding="utf-8"))
    review_bundle = json.loads(review_path.read_text(encoding="utf-8"))
    if clip_bundle.get("season") != "20262027" or review_bundle.get("season") != "20262027":
        raise ValueError("Ledger event evidence must match the 2026-27 NHL season")
    clip_stamp = clip_bundle.get("observed_at")
    review_stamp = review_bundle.get("snapshot_as_of")
    if not clip_stamp or not review_stamp:
        raise ValueError("Ledger event evidence is missing its publication timestamp")

    clips = clip_index(clip_bundle)
    reviews = load_snapshot_review(review_path)
    corrections = load_corrections(base / "data", as_of=as_of)
    use_clips = current({"published_at": clip_stamp}, as_of)
    use_reviews = current({"published_at": review_stamp}, as_of)
    coverage = {
        "clip_bundle_observed_at": clip_stamp,
        "clip_annotations_available": len(clips),
        "clip_event_matches": 0,
        "clip_fields_applied": 0,
        "clip_source_receipts_added": 0,
        "snapshot_review_as_of": review_stamp,
        "snapshot_review_events_available": len(reviews),
        "snapshot_review_event_matches": 0,
        "snapshot_review_fields_available": sum(len(row.get("fields", {})) for row in reviews.values()),
        "snapshot_review_fields_applied": 0,
        "snapshot_review_source_receipts_added": 0,
        "enriched_events": 0,
        "conflict_count": 0,
        "conflicts": [],
    }
    conflicts = []
    enriched = []
    for original in events:
        row = dict(original)
        normalized = dict(row)
        normalized.setdefault("timeInPeriod", row.get("time_in_period"))
        normalized.setdefault("clip", row.get("clip") or row.get("highlight_url") or row.get("replay_url"))
        key = event_key(row)
        sources = {}
        stamps = []

        if use_clips:
            annotation = clips.get(key)
            clip_source = (annotation or {}).get("source")
            if (annotation and row.get("emptyNet") is False and clip_id(clip_source)
                    and clip_id(clip_source) == clip_id(normalized.get("clip"))):
                coverage["clip_event_matches"] += 1
                for field in ("finishingAction", "goalieTarget", "edgeArea", "shooterArchetype"):
                    value = annotation.get(field)
                    if not value:
                        continue
                    existing = row.get(field)
                    if existing and existing != value:
                        conflicts.append({"event": list(key), "field": field,
                                          "existing": existing, "ledger_value": value,
                                          "source": annotation.get(field + "Source") or clip_source})
                        continue
                    if not existing:
                        row[field] = value
                        coverage["clip_fields_applied"] += 1
                    source = annotation.get(field + "Source") or clip_source
                    if field in ("edgeArea", "shooterArchetype"):
                        source_field = field + "Source"
                        if not row.get(source_field):
                            row[source_field] = source
                            coverage["clip_source_receipts_added"] += 1
                    if source:
                        sources[field] = source
                        stamps.append(clip_stamp)

        if use_reviews:
            review = reviews.get(key)
            if review:
                coverage["snapshot_review_event_matches"] += 1
                # Re-run the existing public-Ledger validator with the reviewed
                # fields cleared, so it validates exact PBP identity and source
                # receipts even when a matching value was already present.
                probe = dict(normalized)
                for field, source_field in REVIEW_FIELDS.items():
                    probe.pop(field, None)
                    probe.pop(source_field, None)
                candidate = enrich_snapshot_review(probe, reviews)
                for field, source_field in REVIEW_FIELDS.items():
                    receipt = review.get("fields", {}).get(field)
                    if not receipt or candidate.get(field) != receipt.get("value"):
                        continue
                    value = receipt["value"]
                    existing = row.get(field)
                    if existing and existing != value:
                        conflicts.append({"event": list(key), "field": field,
                                          "existing": existing, "ledger_value": value,
                                          "source": receipt.get("source")})
                        continue
                    if not existing:
                        row[field] = value
                        coverage["snapshot_review_fields_applied"] += 1
                    if not row.get(source_field) and candidate.get(source_field):
                        row[source_field] = candidate[source_field]
                        coverage["snapshot_review_source_receipts_added"] += 1
                    sources[field] = receipt["source"]
                    stamps.append(review_stamp)

        if sources:
            row["ledger_evidence_sources"] = {
                **(row.get("ledger_evidence_sources") or {}), **sources
            }
            row["ledger_evidence_published_at"] = max(stamps, key=utc_instant)
            coverage["enriched_events"] += 1
        apply_corrections(row, corrections)
        enriched.append(row)

    coverage["conflict_count"] = len(conflicts)
    coverage["conflicts"] = conflicts[:50]
    return enriched, coverage


def enrich_goal_creation_evidence(events, as_of, root=None):
    """Join source-backed creation annotations to the exact credited goal event."""
    base = Path(root) if root else Path(__file__).resolve().parents[1]
    path = base / "data" / "ledger-goal-creation-evidence-2025-26.json"
    bundle = json.loads(path.read_text(encoding="utf-8"))
    if bundle.get("season") != "20252026":
        raise ValueError("Goal-creation evidence must match the 2025-26 NHL season")
    observed_at = bundle.get("observed_at")
    if not observed_at:
        raise ValueError("Goal-creation evidence snapshot is missing its observation timestamp")

    coverage = {
        "snapshot_observed_at": observed_at,
        "annotations_available": len(bundle.get("annotations", [])),
        "exact_event_matches": 0,
        "fields_applied": 0,
        "unmatched_annotations": [],
        "conflicts": [],
        "status": "NOT_YET_AVAILABLE_AS_OF_RUN",
    }
    if not current({"published_at": observed_at}, as_of):
        return [dict(event) for event in events], coverage
    coverage["status"] = "APPLIED"
    annotations = {}
    for annotation in bundle.get("annotations", []):
        key = tuple(str(annotation.get(k) or "") for k in ("gameId", "eventId", "shooterId"))
        source = annotation.get("source")
        published_at = annotation.get("published_at")
        # Roto/video pages often expose a publication date without a time.
        # Normalize that date to its UTC start and retain the source precision.
        if isinstance(published_at, str) and len(published_at) == 10:
            published_at = published_at + "T00:00:00Z"
        if (not all(key) or annotation.get("selfCreated") is not True
                or str(key[2]) not in [str(x) for x in annotation.get("creatorIds", [])]
                or not isinstance(source, str) or not source.startswith("https://www.nhl.com/video/")
                or not current({"published_at": published_at}, as_of)):
            raise ValueError("Invalid or unsupported official video creation annotation")
        annotations[key] = {**annotation, "published_at": published_at}

    enriched = []
    matched = set()
    for original in events:
        row = dict(original)
        key = tuple(str(row.get(k) or "") for k in ("gameId", "eventId", "shooterId"))
        annotation = annotations.get(key)
        if annotation and row.get("type") == "goal" and row.get("credited") is True and row.get("emptyNet") is False:
            coverage["exact_event_matches"] += 1
            matched.add(key)
            source = annotation["source"]
            published_at = annotation["published_at"]
            if row.get("selfCreated") is True and row.get("selfCreatedSource") not in (None, source):
                coverage["conflicts"].append({
                    "event": list(key), "existing_source": row.get("selfCreatedSource"),
                    "ledger_source": source,
                })
            else:
                if row.get("selfCreated") is not True:
                    row["selfCreated"] = True
                    coverage["fields_applied"] += 1
                creator_ids = [str(x) for x in annotation.get("creatorIds", [])]
                if row.get("creatorIds") != creator_ids:
                    row["creatorIds"] = creator_ids
                    coverage["fields_applied"] += 1
                row["selfCreatedSource"] = source
                row["selfCreatedPublishedAt"] = published_at
                row["selfCreatedDescription"] = annotation.get("description")
        enriched.append(row)

    coverage["unmatched_annotations"] = [
        list(key) for key in annotations if key not in matched
    ]
    return enriched, coverage


def attach_ledger_events_to_profiles(permanent, events):
    """Make newly joined Ledger events available to G0's concession lookup."""
    out = dict(permanent or {})
    verified = list(out.get("verified_goal_event_ledger", []))
    annotations = list(out.get("scorer_archetype_annotations", []))
    for event in events:
        sources = event.get("ledger_evidence_sources") or {}
        published = event.get("ledger_evidence_published_at")
        if not sources or not published:
            continue
        row = dict(event)
        row["published_at"] = published
        row["annotation_source"] = (
            sources.get("shooterArchetype") or sources.get("edgeArea")
            or sources.get("finishingAction") or sources.get("goalieTarget")
        )
        verified.append(row)
        if event.get("shooterArchetype"):
            source = event.get("shooterArchetypeSource") or sources.get("shooterArchetype")
            if source:
                annotation = dict(row)
                annotation["source"] = source
                annotations.append(annotation)
    out["verified_goal_event_ledger"] = verified
    out["scorer_archetype_annotations"] = annotations
    return out



def permanent_goal_rows(permanent, as_of):
    """Expose already documented player-card events under the common event schema."""
    stamp = permanent.get("as_of")
    if not current({"as_of": stamp}, as_of):
        return []
    out = []
    for group, field in (("skaters", "goal_events"), ("goalies", "hand_position_concession_events")):
        for pid, profile in permanent.get(group, {}).items():
            for original in profile.get(field, []):
                row = dict(original)
                # The published card is the observation receipt, not the game date.
                row.setdefault("published_at", stamp)
                if not current(row, as_of) or not row.get("source"):
                    continue
                game, event, shooter, goalie = event_key(row)
                if not all((game, event, shooter, goalie)):
                    continue
                if str(pid) != (shooter if group == "skaters" else goalie):
                    continue
                row.update(gameId=game, eventId=event, shooterId=shooter, goalieId=goalie)
                # A permanent card's explicit reviewed target_lane is distinct
                # from an approximate provider zone or raw coordinates.
                if row.get("target_lane") and not row.get("edgeArea"):
                    row["edgeArea"] = normalize_lane(row["target_lane"])
                    row["edgeAreaSource"] = row["source"]
                for camel, snake in (("finishingAction", "finishing_action"),
                                     ("goalieTarget", "goalie_target"),
                                     ("shooterArchetype", "shooter_archetype"),
                                     ("shooterArchetypeSource", "shooter_archetype_source"),
                                     ("edgeArea", "edge_area"),
                                     ("edgeAreaSource", "edge_area_source")):
                    if not row.get(camel) and row.get(snake):
                        row[camel] = row[snake]
                out.append(row)
    return out

def merge_concession_receipts(rows, as_of):
    """Join complementary fields only across the same credited goal identity.
    Conflicting exact lanes or event-specific styles are not resolved by row order.
    """
    grouped = defaultdict(list)
    for row in rows:
        if not isinstance(row, dict):
            continue
        key = event_key(row)
        if not all(key) or not row.get("source"):
            continue
        if (row.get("published_at") or row.get("as_of")) and not current(row, as_of):
            continue
        grouped[key].append(row)
    result = []
    for key, copies in grouped.items():
        # Keep original records and their source metadata. Add the common
        # sourced fields to copies of the same goal; never invent a field.
        lanes = {}
        styles = {}
        for row in copies:
            zone = normalize_lane(row.get("target_lane") or
                (row.get("edgeArea") if row.get("edgeAreaSource") else None) or
                (row.get("edge_area") if row.get("edge_area_source") else None))
            zone_src = row.get("edgeAreaSource") or row.get("edge_area_source") or row.get("source")
            style = label(row.get("shooterArchetype") or row.get("shooter_archetype"))
            style_src = row.get("shooterArchetypeSource") or row.get("shooter_archetype_source")
            if zone and zone_src:
                lanes[zone] = zone_src
            if style and style_src:
                styles[style] = style_src
        for original in copies:
            row = dict(original)
            if len(lanes) == 1:
                zone, source = next(iter(lanes.items()))
                row.update(edgeArea=zone, edgeAreaSource=source)
            elif len(lanes) > 1:
                # The independent raw copies remain in the supplied Ledger.
                row.pop("target_lane", None)
                for field in ("edgeArea", "edgeAreaSource", "edge_area", "edge_area_source"):
                    row.pop(field, None)
            if len(styles) == 1:
                style, source = next(iter(styles.items()))
                row.update(shooterArchetype=style, shooterArchetypeSource=source)
            elif len(styles) > 1:
                for field in ("shooterArchetype", "shooterArchetypeSource",
                              "shooter_archetype", "shooter_archetype_source"):
                    row.pop(field, None)
            result.append(row)
    return result

def ledgers_by_id(permanent, scouting, as_of):
    """Index saved event annotations across camelCase and permanent snake_case IDs."""
    out = defaultdict(list)
    rows = list(permanent.get("verified_goal_event_ledger", [])) + permanent_goal_rows(permanent, as_of)
    for profile in (scouting or {}).get("skaters", {}).values():
        rows.extend(profile.get("goals", []))
    for profile in (scouting or {}).get("goalies", {}).values():
        rows.extend(profile.get("concessions", []))
    corrections=load_corrections(as_of=as_of)
    for row in rows:
        key = event_key(row)
        if all(key) and row.get("source") and current(row, as_of):
            candidate=dict(available_review_fields(row,as_of))
            apply_corrections(candidate,corrections,scouting=True)
            out[key].append(candidate)
    return out


def connect_goal_events(events, saved):
    """Join evidence only onto validated official credited goals, never invent a goal."""
    out = []
    for event in events:
        key = event_key(event)
        result = dict(event)
        for fields, aliases in (
            (("finishingAction",), ("finishing_action",)),
            (("goalieTarget",), ("goalie_target",)),
            (("goalZone",), ("goal_zone",)),
            (("edgeArea", "edgeAreaSource"), ("edge_area", "edge_area_source")),
            (("shooterArchetype", "shooterArchetypeSource"),
             ("shooter_archetype", "shooter_archetype_source")),
        ):
            candidates = {}
            for row in saved.get(key, ()):
                src = (row.get(REVIEW_FIELDS.get(fields[0],"")) if row.get(fields[0]+"PublishedAt") else None) or row.get("annotation_source") or row.get("source")
                values = tuple(row.get(field) or row.get(alias) for field, alias in zip(fields, aliases))
                if not src or not all(values):
                    continue
                if len(fields) == 1 and not ("nhl.com/" in src or "nhle.com/" in src):
                    continue
                candidates[values] = src
            existing = tuple(result.get(field) or result.get(alias) for field, alias in zip(fields, aliases))
            if not any(existing) and len(candidates) == 1:
                values, src = next(iter(candidates.items()))
                result.update(zip(fields, values))
                result.setdefault("saved_ledger_annotation_sources", {})[fields[0]] = src
        out.append(result)
    return out


def target_archetypes(conceded, lane):
    if not lane:
        return []
    out = []
    for event in conceded:
        event_lane = normalize_lane(
            event.get("target_lane") or
            (event.get("edgeArea") if event.get("edgeAreaSource") else None)
        )
        archetype = label(event.get("shooterArchetype") or event.get("shooter_archetype"))
        source = event.get("shooterArchetypeSource") or event.get("shooter_archetype_source")
        if event_lane != lane or not archetype or not source:
            continue
        out.append({
            "game_id": str(event.get("gameId") or event.get("game_id")),
            "event_id": str(event.get("eventId") or event.get("event_id")),
            "archetype": archetype,
            "source": source,
            "goal_zone": lane,
            "goal_zone_source": event.get("edgeAreaSource") or event.get("edge_area_source"),
        })
    return out


def style_available(row, cutoff):
    stamp = row.get("shooterArchetypePublishedAt")
    return not stamp or current({"published_at": stamp}, cutoff)


def profile_labels(permanent, scouting, as_of):
    saved = set()
    if current(permanent, as_of):
        saved.update(label(v) for v in permanent.get("documented_archetype_labels", []))
    saved.update(label(e["shooterArchetype"]) for e in scouting.get("goals", [])
                 if current(e, as_of) and style_available(e, as_of) and e.get("shooterArchetypeSource")
                 and e.get("shooterArchetype"))
    return sorted(saved - {""})


def published_card_archetype_evidence(card, kind, season, as_of):
    """Return the exact sourced archetype receipts used by the public Ledger category view."""
    if not isinstance(card, dict) or not isinstance(season, str) or len(season) != 8:
        return []
    goalie = kind == "goalies"
    own_field = "goalieId" if goalie else "shooterId"

    def game_event_key(row):
        return (str(row.get("gameId") or row.get("game_id") or ""),
                str(row.get("eventId") or row.get("event_id") or ""))

    def same_id(left, right):
        return left is not None and right is not None and str(left) == str(right)

    def in_season(row):
        game_id = game_event_key(row)[0]
        return (len(game_id) == 10 and game_id.isdigit()
                and game_id.startswith(season[:4] + "02"))

    def belongs_to_card(row):
        return (isinstance(row, dict) and in_season(row)
                and same_id(row.get(own_field) or row.get("goalie_id" if goalie else "shooter_id"),
                            card.get("player_id")))

    official = {
        game_event_key(row): available_review_fields(row,as_of)
        for row in card.get("official_goal_events", [])
        if belongs_to_card(row) and game_event_key(row)[0] and game_event_key(row)[1]
    }
    annotation_field = "scorer_annotations_against" if goalie else "scorer_archetype_annotations"
    annotations = {}
    for row in card.get(annotation_field, []) or []:
        key = game_event_key(row)
        if (belongs_to_card(row) and all(key) and current(row, as_of)
                and row.get("source") and row.get("shooterArchetype")):
            annotations.setdefault(key, []).append(row)

    evidence = {}
    for event in card.get("joined_goal_events", []) or []:
        event=available_review_fields(event,as_of)
        key = game_event_key(event)
        if not belongs_to_card(event) or not all(key):
            continue
        credited = official.get(key)
        if not credited or not same_id(credited.get("shooterId"), event.get("shooterId")):
            continue
        if ((credited.get("goalieId") is not None or event.get("goalieId") is not None)
                and not same_id(credited.get("goalieId"), event.get("goalieId"))):
            continue

        blocked = set()
        for source_row in (event, credited):
            blocked.update(r.get("field") for r in source_row.get("field_conflicts", [])
                           if isinstance(r, dict) and r.get("field"))
            blocked.update(r.get("field") for r in source_row.get("field_reviews", [])
                           if isinstance(r, dict) and r.get("resolved") is False and r.get("field"))
        if "shooterArchetype" in blocked:
            continue

        def add(value, source, receipt, evidence_type):
            archetype = label(value)
            if not archetype or not source:
                return
            published_at = (receipt.get("shooterArchetypePublishedAt") or receipt.get("published_at") or receipt.get("observed_at")
                            or event.get("published_at") or event.get("observed_at")
                            or (as_of.isoformat() if hasattr(as_of, "isoformat") else str(as_of)))
            row = {
                "gameId": key[0], "eventId": key[1],
                "shooterId": str(event.get("shooterId")),
                "goalieId": str(event.get("goalieId") or credited.get("goalieId") or ""),
                "date": event.get("date") or credited.get("date"),
                "shooterArchetype": archetype, "source": source,
                "published_at": published_at, "ledger_category_evidence_type": evidence_type,
            }
            evidence[(key[0], key[1], archetype, source)] = row

        direct = label(event.get("shooterArchetype"))
        field_publication = event.get("shooterArchetypePublishedAt")
        if (direct and event.get("shooterArchetypeSource")
                and (not field_publication or current({"published_at": field_publication}, as_of))):
            add(direct, event.get("shooterArchetypeSource"), event, "joined_goal_event")

        matched_annotations = [
            row for row in annotations.get(key, [])
            if same_id(row.get("shooterId"), event.get("shooterId"))
            and same_id(row.get("goalieId"), event.get("goalieId"))
        ]
        annotation_labels = {label(row.get("shooterArchetype")) for row in matched_annotations
                             if row.get("source") and label(row.get("shooterArchetype"))}
        if len(annotation_labels) == 1:
            for row in matched_annotations:
                if label(row.get("shooterArchetype")) in annotation_labels:
                    add(row.get("shooterArchetype"), row.get("source"), row,
                        "matched_scorer_annotation")

    return [evidence[key] for key in sorted(evidence)]


def published_card_archetype_labels(card, kind, season, as_of):
    """Mirror the public Ledger's sourced, current-season archetype category lookup."""
    return sorted({row["shooterArchetype"]
                   for row in published_card_archetype_evidence(card, kind, season, as_of)})


def archetype_decision(known, target):
    # G2 consumes both documented goalie-wide archetype weaknesses and any
    # exact G0-lane concession annotations. The exact-lane records remain
    # separately identified; they do not hide a weakness category already
    # documented on the goalie's complete Ledger card.
    exact_targets = {
        label(t.get("archetype")) for t in target
        if t.get("lane_status", "EXACT") == "EXACT" and label(t.get("archetype"))
    }
    profile_targets = {
        label(t.get("archetype")) for t in target
        if t.get("lane_status") == "GOALIE_PROFILE" and label(t.get("archetype"))
    }
    targets = exact_targets | profile_targets
    if exact_targets and profile_targets:
        scope = "EXACT_TARGET_LANE_AND_GOALIE_CONCESSION_PROFILE"
    elif exact_targets:
        scope = "EXACT_TARGET_LANE"
    elif profile_targets:
        scope = "GOALIE_CONCESSION_PROFILE"
    else:
        scope = "UNRESOLVED"
    known = sorted({label(value) for value in known if label(value)})
    matched = sorted(set(known) & targets)
    status = ("PENDING" if not targets or not known else
              "PASS" if matched else "ELIMINATED")
    return {"decision": status, "labels": known, "matching_tags": matched,
            "gate_0_target_archetypes": sorted(targets),
            "archetype_match_scope": scope,
            "target_archetype_receipts": target,
            "decision_basis": "documented scorer archetypes matched to target-goalie credited concessions; exact G0-lane receipts and goalie-wide Ledger weakness categories are both retained"}


def saved_goalie_zones(profiles, as_of, scouting=None):
    """Expose only the official zone receipts already stored in the Ledger."""
    out = {}
    for pid, p in profiles.get("goalies", {}).items():
        snap = p.get("latest_goalie_edge_zone_profile") or {}
        if not snap.get("source") or not current(snap, as_of):
            continue
        areas = {}
        for area, row in (snap.get("zones") or {}).items():
            if not isinstance(row, dict):
                continue
            shots, saves, goals = (row.get(k) for k in ("shots", "saves", "goals"))
            rate = row.get("save_pct")
            if not all(type(x) is int and x >= 0 for x in (shots, saves, goals)) or not shots or shots != saves + goals:
                continue
            if not isinstance(rate, (int, float)) or not 0 <= rate <= 1:
                continue
            areas[normalize_lane(area)] = {
                "shotsAgainst": shots, "saves": saves, "goalsAgainst": goals,
                "savePctg": rate, "leaguePercentile": row.get("league_percentile"),
            }
        if areas:
            out[str(pid)] = {"areas": areas, "source": snap["source"],
                             "published_at": snap["as_of"],
                             "permanent_ledger_version": profiles.get("version")}
    for pid, goalie in (scouting or {}).get("goalies", {}).items():
        row = goalie.get("edge") or {}
        if not row.get("source") or not current(row, as_of):
            continue
        previous = out.get(str(pid), {})
        if previous and utc_instant(previous["published_at"]) >= utc_instant(row["published_at"]):
            continue
        areas = {}
        for lane, evidence in (row.get("areas") or {}).items():
            shots, saves, goals = (evidence.get(k) for k in ("shotsAgainst", "saves", "goalsAgainst"))
            rate = evidence.get("savePctg")
            if (all(type(n) is int and n >= 0 for n in (shots, saves, goals))
                    and shots and shots == saves + goals and isinstance(rate, (int, float))
                    and 0 <= rate <= 1):
                areas[normalize_lane(lane)] = evidence
        if areas:
            out[str(pid)] = {**row, "areas": areas, "scouting_ledger_as_of": scouting.get("as_of")}
    return out


def concession_styles(profile, ledger, scouting, goalie_id, lane, as_of):
    """Resolve G0 credited-goal concessions to permanent scorer profiles.

    Exact lane receipts can inform G2. Approximate provider zones and missing
    scorer annotations are returned as PENDING audit rows, never as zero or
    as a negative archetype match.
    """
    skaters = ledger.get("skaters") or {}
    saved_skaters = (scouting or {}).get("skaters") or {}
    saved_goalies = (scouting or {}).get("goalies") or {}
    verified_rows = [
        row for row in [*(ledger.get("verified_goal_event_ledger") or []),
                        *permanent_goal_rows(ledger, as_of)]
        if str(row.get("goalieId") or row.get("goalie_id") or "") == str(goalie_id)
        and current(row, as_of)
    ]
    rows = [*(profile.get("hand_position_concession_events") or []),
            *((saved_goalies.get(str(goalie_id)) or {}).get("concessions") or []),
            *verified_rows]
    rows = merge_concession_receipts(rows, as_of)
    annotations = [
        *(ledger.get("scorer_archetype_annotations") or []),
        *(profile.get("scorer_annotations_against") or []),
    ]
    annotation_index = {}
    for annotation in annotations:
        if not isinstance(annotation, dict) or not current(annotation, as_of):
            continue
        key = event_key(annotation)
        if all(key) and annotation.get("shooterArchetype") and annotation.get("source"):
            annotation_index[key] = annotation

    try:
        cutoff = as_of.date().isoformat()
        year = as_of.year if as_of.month >= 9 else as_of.year - 1
        season_start = f"{year}-09-01"
    except AttributeError:
        cutoff = str(as_of)[:10]
        year = int(cutoff[:4]) if cutoff[5:7] >= "09" else int(cutoff[:4]) - 1
        season_start = f"{year}-09-01"

    result = {}
    # The public Master Ledger exposes a goalie-wide "documented scorer
    # archetypes conceded to" category. Consume those exact card receipts
    # directly; do not require a second reconstruction through lane-event
    # indexes before G2 can see a category already displayed on the card.
    for category in profile.get("documented_concession_archetype_evidence", []) or []:
        if not isinstance(category, dict) or not current(category, as_of):
            continue
        archetype = label(category.get("shooterArchetype"))
        source = category.get("source")
        game_id = str(category.get("gameId") or "")
        event_id = str(category.get("eventId") or "")
        shooter_id = str(category.get("shooterId") or "")
        if not archetype or not source or not game_id or not event_id or not shooter_id:
            continue
        scorer = skaters.get(shooter_id) or {}
        saved_scorer = saved_skaters.get(shooter_id) or {}
        result[(game_id, event_id, archetype, "GOALIE_PROFILE")] = {
            "game_id": game_id, "event_id": event_id,
            "date": category.get("date"), "goalie_id": str(goalie_id),
            "shooter_id": shooter_id, "shooter_name": (
                scorer.get("name") or saved_scorer.get("name")
            ),
            "goal_zone": None, "lane_status": "GOALIE_PROFILE",
            "lane_pending_reason": "documented goalie-wide Master Ledger weakness category; no exact G0 lane asserted",
            "goal_zone_source": source,
            "archetype": archetype, "source": source,
            "evidence_type": "published_master_ledger_goalie_card_category",
            "scorer_profile_receipt": {
                "player_id": shooter_id,
                "name": scorer.get("name") or saved_scorer.get("name"),
                "profile_as_of": ledger.get("as_of"),
                "documented_archetype_labels": profile_labels(
                    {**scorer, "as_of": ledger.get("as_of")}, saved_scorer, as_of
                ),
                "profile_link_status": "LINKED" if scorer or saved_scorer else "PROFILE_NOT_FOUND",
            },
        }
    for row in rows:
        if not isinstance(row, dict):
            continue
        event_date = row.get("date")
        if not isinstance(event_date, str) or len(event_date) != 10:
            continue
        if not season_start <= event_date < cutoff:
            continue

        game_id = str(row.get("gameId") or row.get("game_id") or "")
        event_id = str(row.get("eventId") or row.get("event_id") or "")
        sid = str(row.get("shooterId") or row.get("shooter_id") or "")
        observed_goalie = str(row.get("goalieId") or row.get("goalie_id") or goalie_id)
        if not (game_id and event_id and sid and observed_goalie == str(goalie_id)):
            continue

        exact_lane = normalize_lane(
            row.get("target_lane") or
            (row.get("edgeArea") if row.get("edgeAreaSource") else None)
        )
        provider_lane = normalize_lane(row.get("providerOriginZone"))
        approximate = row.get("providerOriginApproximate") is True
        if lane is None:
            lane_status = "GOALIE_PROFILE"
            lane_reason = "goalie-wide credited concession; no exact selected-lane claim"
        elif exact_lane == lane:
            lane_status = "EXACT"
            lane_reason = None
        elif approximate and provider_lane == lane:
            lane_status = "PENDING"
            lane_reason = ("provider-origin lane is approximate and does not establish "
                           "an exact NHL EDGE goalie-concession lane")
            if exact_lane:
                lane_reason = ("approximate provider lane conflicts with the separately "
                               "recorded exact lane")
        else:
            continue

        scorer = skaters.get(sid) or {}
        saved_scorer = saved_skaters.get(sid) or {}
        known = profile_labels(
            {**scorer, "as_of": ledger.get("as_of")},
            saved_scorer, as_of,
        )
        key = (game_id, event_id, sid, str(goalie_id))
        annotation = annotation_index.get(key)
        style_row = row if style_available(row, as_of) else {}
        if annotation and not style_available(annotation, as_of):
            annotation = None
        event_style = label(style_row.get("shooterArchetype") or
                            (annotation or {}).get("shooterArchetype"))
        event_style_source = (style_row.get("shooterArchetypeSource") or
                              (annotation or {}).get("source"))
        tags = [event_style] if event_style else known

        profile_name = scorer.get("name") or saved_scorer.get("name") or row.get("shooter_name")
        profile_receipt = {
            "player_id": sid,
            "name": profile_name,
            "profile_as_of": ledger.get("as_of"),
            "documented_archetype_labels": known,
            "profile_source": (scorer.get("profile_sources") or {}).get("archetypes"),
            "profile_link_status": "LINKED" if scorer or saved_scorer else "PROFILE_NOT_FOUND",
        }
        base = {
            "game_id": game_id,
            "event_id": event_id,
            "date": event_date,
            "goalie_id": str(goalie_id),
            "shooter_id": sid,
            "shooter_name": profile_name,
            "goal_zone": exact_lane,
            "provider_origin_zone": provider_lane,
            "lane_status": lane_status,
            "lane_pending_reason": lane_reason,
            "goal_zone_source": row.get("edgeAreaSource") or row.get("source") or row.get("target_profile_source"),
            "scorer_profile_receipt": profile_receipt,
            "evidence_type": "credited_goal_event_linked_to_permanent_shooter_profile",
        }

        if tags:
            for tag in sorted({label(value) for value in tags if label(value)}):
                receipt_row = {
                    **base,
                    "archetype": tag,
                    "source": event_style_source or
                              (annotation or {}).get("source") or
                              row.get("shooterArchetypeSource") or
                              row.get("source") or
                              profile_receipt.get("profile_source"),
                    "evidence_type": ("event_level_scorer_archetype_annotation"
                                      if event_style else
                                      "credited_goal_event_linked_to_saved_shooter_profile"),
                }
                result[(game_id, event_id, tag, lane_status)] = receipt_row
        else:
            pending = {
                **base,
                "archetype": None,
                "decision": "PENDING",
                "pending_reason": (
                    lane_reason if lane_status == "PENDING" else
                    "credited concession is linked to its permanent shooter profile, "
                    "but no source-backed scorer-archetype annotation is attached"
                ),
            }
            result[(game_id, event_id, "", lane_status)] = pending

    return [result[key] for key in sorted(result)]


def verified_finish_index(permanent, cutoff):
    """Index exact credited events for the pregame scorer lookup."""
    index = defaultdict(list)
    if current(permanent, cutoff):
        for event in permanent.get("verified_goal_event_ledger") or []:
            key = event_key(event)
            if all(key) and current(event, cutoff) and event.get("source"):
                index[key[:2]].append(event)
    return index


def documented_finish(goal, rows, cutoff):
    """Use the scorer's own finish and an independently credited NHL play."""
    source = goal.get("annotation_source")
    game, event, player, goalie = event_key(goal)
    if (not all(k.isdigit() and int(k) > 0 for k in (game, event, player, goalie))
            or goal.get("type") != "goal" or goal.get("emptyNet") is not False
            or goal.get("official_source") != f"https://api-web.nhle.com/v1/gamecenter/{game}/play-by-play"
            or not str(source).startswith("https://www.nhl.com/news/")
            or goal.get("source") != source or goal.get("edgeAreaSource") != source
            or goal.get("opportunityOrigin") == "rebound" or goal.get("shooterArchetype")):
        return None
    for row in [goal, *(rows or [])]:
        if any(r.get("field") in ("edgeArea", "finishingAction") and not r.get("resolved")
               for r in (row.get("field_reviews") or []) + (row.get("field_conflicts") or [])):
            return None
        if any(row.get(k) and row[k] != goal[k] for k in ("edgeArea", "finishingAction")
               if goal.get(k)):
            return None
    if (goal.get("edgeArea") == "crease" and goal.get("finishingAction") == "deflection"
            and goal.get("officialShotType") in ("deflected", "tip-in")):
        return "net_front_redirector"
    if (goal.get("edgeArea") in ("low_slot", "high_slot")
            and goal.get("finishingAction") == "one_timer"
            and goal.get("assistEvidenceStatus") == "SUPPORTED"
            and goal.get("assistEvidenceSource") == goal["official_source"]
            and current({"published_at": goal.get("assistEvidencePublishedAt")}, cutoff)
            and goal.get("assist1PlayerId") and str(goal["assist1PlayerId"]) != player):
        return "interior_receiver"
    return None


def credited_styles(own, index, pid, cutoff):
    """Positive evidence only. Never convert an unannotated shot into a style."""
    receipts = []
    for goal in own:
        key = event_key(goal)
        rows = index.get(key[:2])
        documented = documented_finish(goal, rows, cutoff)
        # valid_goals has already rejected future and contradictory PBP rows.
        # A dated official NHL goal and its own recap are independent receipts.
        if (not rows and all(k.isdigit() and int(k) > 0 for k in key)
                and goal.get("type") == "goal"
                and goal.get("emptyNet") is False
                and goal.get("official_source") ==
                    f"https://api-web.nhle.com/v1/gamecenter/{key[0]}/play-by-play"
                and goal.get("source") == goal.get("annotation_source")
                and str(goal.get("annotation_source")).startswith("https://www.nhl.com/news/")
                and (goal.get("opportunityOrigin") == "rebound" or documented)
                and not goal.get("shooterArchetype")):
            rows = [dict(goal, source=goal["official_source"])]
        if (not rows or key[2] != str(pid) or goal.get("credited") is not True
                or goal.get("emptyNet") or not current(goal, cutoff)
                or not goal.get("date") or any(event_key(row) != key
                    or row.get("date") != goal["date"] or row.get("emptyNet")
                    or row.get("credited") is False for row in rows)):
            continue
        if not style_available(goal, cutoff):
            continue
        tag = label(goal.get("shooterArchetype"))
        source = goal.get("shooterArchetypeSource")
        if (not tag and goal.get("opportunityOrigin") == "rebound"
                and str(goal.get("annotation_source")).startswith("https://www.nhl.com/news/")):
            tag, source = "rebound_finisher", goal["annotation_source"]
        if not tag and documented:
            tag, source = documented, goal["annotation_source"]
        if not tag and not goal.get("opportunityOrigin"):
            # This is a provider flag on the exact credited goal, never a shot count.
            evidence = [row.get("moneyPuckGoalEvidence") or {} for row in rows]
            if (any(e.get("rebound") is True and e.get("providerShotId")
                    and e.get("source") == "https://moneypuck.com/data.htm" for e in evidence)
                    and not any(e.get("rebound") is False for e in evidence)
                    and all(row.get("opportunityOrigin") in (None, "", "rebound") for row in rows)):
                tag, source = "rebound_finisher", "https://moneypuck.com/data.htm"
        if any(review.get("field") in ("shooterArchetype", "opportunityOrigin")
               and not review.get("resolved") for row in [goal, *rows]
               for review in (row.get("field_conflicts") or []) + (row.get("field_reviews") or [])):
            continue
        if not tag or not source or any(label(row.get("shooterArchetype")) not in ("", tag)
                                         for row in rows):
            continue
        receipts.append(dict(event=key, archetype=tag, source=source, date=goal["date"],
                             ledger_source=rows[0]["source"]))
    return receipts
