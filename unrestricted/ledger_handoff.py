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


def ledgers_by_id(permanent, scouting, as_of):
    """Index only saved event annotations, with scorer and goalie keys intact."""
    out = defaultdict(list)
    rows = list(permanent.get("verified_goal_event_ledger", []))
    for profile in scouting.get("skaters", {}).values():
        rows.extend(profile.get("goals", []))
    for profile in scouting.get("goalies", {}).values():
        rows.extend(profile.get("concessions", []))
    for row in rows:
        key = tuple(str(row.get(k) or "") for k in ("gameId", "eventId", "shooterId", "goalieId"))
        if all(key) and row.get("source") and current(row, as_of):
            out[key].append(row)
    return out


def connect_goal_events(events, saved):
    """Join evidence only onto validated official credited goals, never invent a goal."""
    out = []
    for event in events:
        key = tuple(str(event.get(k) or "") for k in ("gameId", "eventId", "shooterId", "goalieId"))
        result = dict(event)
        for fields in (
            ("finishingAction",), ("goalieTarget",), ("goalZone",),
            ("edgeArea", "edgeAreaSource"), ("shooterArchetype", "shooterArchetypeSource"),
        ):
            candidates = {}
            for row in saved.get(key, ()):
                src = row.get("annotation_source") or row.get("source")
                if not src or not all(row.get(f) for f in fields):
                    continue
                if len(fields) == 1 and not ("nhl.com/" in src or "nhle.com/" in src):
                    continue
                candidates[tuple(row[f] for f in fields)] = src
            if not any(result.get(f) for f in fields) and len(candidates) == 1:
                values, src = next(iter(candidates.items()))
                result.update(zip(fields, values))
                result.setdefault("saved_ledger_annotation_sources", {})[fields[0]] = src
        out.append(result)
    return out


def target_archetypes(conceded, lane):
    if not lane:
        return []
    return [
        {"game_id": str(e["gameId"]), "event_id": str(e["eventId"]),
         "archetype": label(e["shooterArchetype"]), "source": e["shooterArchetypeSource"],
         "goal_zone": lane, "goal_zone_source": e["edgeAreaSource"]}
        for e in conceded
        if e.get("edgeAreaSource") and normalize_lane(e.get("edgeArea")) == lane
        and e.get("shooterArchetypeSource") and label(e.get("shooterArchetype"))
    ]


def profile_labels(permanent, scouting, as_of):
    saved = set()
    if current(permanent, as_of):
        saved.update(label(v) for v in permanent.get("documented_archetype_labels", []))
    saved.update(label(e["shooterArchetype"]) for e in scouting.get("goals", [])
                 if current(e, as_of) and e.get("shooterArchetypeSource")
                 and e.get("shooterArchetype"))
    return sorted(saved - {""})


def archetype_decision(known, target):
    targets = {t["archetype"] for t in target}
    matched = sorted(set(known) & targets)
    status = ("PENDING" if not targets or not known else
              "PASS" if matched else "ELIMINATED")
    return {"decision": status, "labels": known, "matching_tags": matched,
            "gate_0_target_archetypes": sorted(targets),
            "target_archetype_receipts": target,
            "decision_basis": "documented ledger shooter labels; no skater goal-zone cutoff"}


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
    """Read the goalie profile's saved concession rows, never live EDGE totals."""
    skaters = ledger.get("skaters") or {}
    saved_skaters = scouting.get("skaters") or {}
    rows = [*(profile.get("hand_position_concession_events") or []),
            *((scouting.get("goalies") or {}).get(goalie_id, {}).get("concessions") or [])]
    result = {}
    for row in rows:
        stamp = row.get("published_at")
        event_date = row.get("date")
        if stamp:
            if not current({"published_at": stamp}, as_of):
                continue
        elif not isinstance(event_date, str) or len(event_date) != 10 or event_date >= as_of.date().isoformat():
            continue
        source = row.get("edgeAreaSource") or row.get("source") or row.get("target_profile_source")
        zone = normalize_lane(row.get("target_lane") or (row.get("edgeArea") if row.get("edgeAreaSource") else None))
        observed_goalie = str(row.get("goalieId") or row.get("goalie_id") or "")
        if not source or not zone or zone != lane or observed_goalie != goalie_id:
            continue
        if not row.get("gameId") or row.get("eventId") is None:
            continue
        sid = str(row.get("shooterId") or row.get("shooter_id") or "")
        style = label(row.get("shooterArchetype")) if row.get("shooterArchetypeSource") else ""
        tags = [style] if style else profile_labels(
            {**skaters.get(sid, {}), "as_of": ledger.get("as_of")},
            saved_skaters.get(sid, {}), as_of,
        )
        for tag in tags:
            key = (str(row["gameId"]), str(row["eventId"]), tag)
            result[key] = {"game_id": key[0], "event_id": key[1], "archetype": tag,
                           "source": row.get("shooterArchetypeSource") or source,
                           "goal_zone": zone, "goal_zone_source": source,
                           "shooter_id": sid,
                           "evidence_type": "credited_goal_event_archetype" if style else "credited_goal_event_linked_to_saved_shooter_profile"}
    return [result[key] for key in sorted(result)]
