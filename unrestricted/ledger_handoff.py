"""Lookup-only handoff from saved records to the Unrestricted gates."""
from collections import defaultdict
try:
    from .permanent_gate_evidence import normalize_lane
    from .unrestricted_blender import utc_instant
except ImportError:
    from permanent_gate_evidence import normalize_lane
    from unrestricted_blender import utc_instant


def label(value):
    return "_".join(str(value or "").lower().replace("-", " ").replace("_", " ").split())


def current(row, as_of):
    try:
        stamp = utc_instant(row.get("published_at") or row.get("as_of"))
        return bool(stamp and as_of and stamp <= as_of)
    except (TypeError, ValueError):
        return False


def event_key(row):
    return tuple(str(row.get(camel) or row.get(snake) or "") for camel, snake in (
        ("gameId", "game_id"), ("eventId", "event_id"),
        ("shooterId", "shooter_id"), ("goalieId", "goalie_id"),
    ))


def ledgers_by_id(permanent, scouting, as_of):
    """Index saved event annotations across camelCase and permanent snake_case IDs."""
    out = defaultdict(list)
    rows = list(permanent.get("verified_goal_event_ledger", []))
    for profile in (scouting or {}).get("skaters", {}).values():
        rows.extend(profile.get("goals", []))
    for profile in (scouting or {}).get("goalies", {}).values():
        rows.extend(profile.get("concessions", []))
    for row in rows:
        key = event_key(row)
        if all(key) and row.get("source") and current(row, as_of):
            out[key].append(row)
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
                src = row.get("annotation_source") or row.get("source")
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


def profile_labels(permanent, scouting, as_of):
    saved = set()
    if current(permanent, as_of):
        saved.update(label(v) for v in permanent.get("documented_archetype_labels", []))
    saved.update(label(e["shooterArchetype"]) for e in scouting.get("goals", [])
                 if current(e, as_of) and e.get("shooterArchetypeSource")
                 and e.get("shooterArchetype"))
    return sorted(saved - {""})


def archetype_decision(known, target):
    # Only exact, source-backed G0 lane events can define the target archetype
    # set. Approximate lanes and unresolved scorer annotations remain pending.
    targets = {
        label(t.get("archetype")) for t in target
        if t.get("lane_status", "EXACT") == "EXACT" and label(t.get("archetype"))
    }
    known = sorted({label(value) for value in known if label(value)})
    matched = sorted(set(known) & targets)
    status = ("PENDING" if not targets or not known else
              "PASS" if matched else "ELIMINATED")
    return {"decision": status, "labels": known, "matching_tags": matched,
            "gate_0_target_archetypes": sorted(targets),
            "target_archetype_receipts": target,
            "decision_basis": "documented scorer archetypes from credited goals matched to exact G0 goalie-concession lanes; missing or approximate evidence remains pending"}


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
    rows = [*(profile.get("hand_position_concession_events") or []),
            *((saved_goalies.get(str(goalie_id)) or {}).get("concessions") or [])]
    annotations = ledger.get("scorer_archetype_annotations") or []
    annotation_index = {}
    for annotation in annotations:
        if not isinstance(annotation, dict) or not current(annotation, as_of):
            continue
        key = tuple(str(annotation.get(k) or "") for k in
                    ("gameId", "eventId", "shooterId", "goalieId"))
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
        if exact_lane == lane:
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
        event_style = label(row.get("shooterArchetype") or
                            (annotation or {}).get("shooterArchetype"))
        event_style_source = (
            row.get("shooterArchetypeSource") or
            (annotation or {}).get("source")
        )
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
