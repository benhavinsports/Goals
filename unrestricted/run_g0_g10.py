"""Unrestricted G0–G10 runner for source-backed pregame evidence snapshots."""
import argparse
from collections import Counter, defaultdict
import json
import math
import sys
from pathlib import Path

# Direct subprocess execution must resolve the shared public-Ledger packages.
_REPO_ROOT = str(Path(__file__).resolve().parents[1])
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

try:
    from .core_contract import MAX_CORE, MIN_CORE, core_size_allowed
    from .unrestricted_blender import current_routes, goal_zone, route_value, utc_instant
except ImportError:  # direct CLI
    from core_contract import MAX_CORE, MIN_CORE, core_size_allowed
    from unrestricted_blender import current_routes, goal_zone, route_value, utc_instant

try:
    from .permanent_gate_evidence import normalize_lane, target_lane
    from .ledger_handoff import archetype_decision, concession_styles, profile_labels, saved_goalie_zones
    from .ledger_handoff import connect_goal_events, ledgers_by_id
    from .ledger_handoff import enrich_official_goal_events, enrich_goal_creation_evidence, attach_ledger_events_to_profiles
except ImportError:
    from permanent_gate_evidence import normalize_lane, target_lane
    from ledger_handoff import archetype_decision, concession_styles, profile_labels, saved_goalie_zones
    from ledger_handoff import connect_goal_events, ledgers_by_id
    from ledger_handoff import enrich_official_goal_events, enrich_goal_creation_evidence, attach_ledger_events_to_profiles

GATES = ("Target selection", "Eligible population", "Shooter archetype", "Handedness",
         "Finishing mechanism", "Deployment", "Defensive interaction", "Puck creation",
         "Finishing ownership", "Collective resolution", "Core assembly")


def eid(value):
    return str(value) if value is not None else ""


def receipt(obj, as_of):
    stamp = utc_instant(obj.get("published_at"))
    return isinstance(obj.get("source"), str) and bool(obj["source"].strip()) and stamp and stamp <= as_of


def selected_lane_goal_evidence(profile, selected_lane, as_of):
    """Read the skater's own credited-goal count in the exact G0 NHL EDGE lane."""
    lane = normalize_lane(selected_lane) if selected_lane else None
    base = {"selected_g0_lane": lane, "decision": "PENDING"}
    if not lane:
        return {**base, "reason": "G0 selected shot-origin lane is unavailable"}
    if not isinstance(profile, dict) or not receipt(profile, as_of):
        return {**base, "reason": "dated official skater NHL EDGE goal-origin profile is unavailable"}
    if (profile.get("sourceType") != "NHL_EDGE_OFFICIAL_SKATER_GOAL_ORIGIN"
            or profile.get("scope") != "NHL_EDGE_SKATER_OWN_GOALS_BY_RINK_ORIGIN"):
        return {**base, "reason": "skater profile is not the official own-credited-goal origin split"}
    areas = profile.get("areas")
    row = areas.get(lane) if isinstance(areas, dict) else None
    if not isinstance(row, dict):
        return {**base, "reason": "selected G0 lane is not present in the skater's official EDGE profile"}
    if row.get("source") not in (None, profile.get("source")):
        return {**base, "reason": "selected-lane row source conflicts with the official skater EDGE profile"}
    goals = row.get("goals")
    if type(goals) is not int or goals < 0:
        return {**base, "reason": "selected-lane credited-goal value is not verified"}
    return {
        **base,
        "decision": "PASS" if goals > 0 else "ZERO_RECORDED",
        "own_credited_goals_in_g0_lane": goals,
        "source": profile.get("source"),
        "published_at": profile.get("published_at"),
        "scope": profile.get("scope"),
        "source_type": profile.get("sourceType"),
        "reason": (
            "official NHL EDGE skater profile documents credited goals in the exact G0 lane"
            if goals > 0 else
            "complete official NHL EDGE skater profile documents zero credited goals in the exact G0 lane"
        ),
    }


def merge_current_goalie_edge_profiles(saved_profiles, collected_profiles, as_of):
    """Merge dated current-slate NHL EDGE goalie profiles into the G0 lookup.

    The permanent ledger remains the saved fallback. A newer, source-backed
    current-slate profile takes precedence for the same goalie. Invalid,
    incomplete, or post-cutoff rows are ignored.
    """
    merged = dict(saved_profiles or {})
    for goalie_id, profile in (collected_profiles or {}).items():
        if not isinstance(profile, dict) or not receipt(profile, as_of):
            continue
        source = profile.get("source")
        if not isinstance(source, str) or not source.startswith("https://"):
            continue
        published = utc_instant(profile.get("published_at"))
        areas = {}
        for raw_lane, row in (profile.get("areas") or {}).items():
            if not isinstance(row, dict):
                continue
            lane = normalize_lane(raw_lane)
            shots = row.get("shotsAgainst")
            saves = row.get("saves")
            goals = row.get("goalsAgainst")
            rate = row.get("savePctg", row.get("save_pct"))
            percentile = row.get("leaguePercentile", row.get("league_percentile"))
            if (not lane or any(type(v) is not int or v < 0 for v in (shots, saves, goals))
                    or shots <= 0 or shots != saves + goals
                    or isinstance(rate, bool) or not isinstance(rate, (int, float))
                    or not math.isfinite(rate) or not 0 <= rate <= 1):
                continue
            if (percentile is not None and
                    (isinstance(percentile, bool) or not isinstance(percentile, (int, float))
                     or not math.isfinite(percentile) or not 0 <= percentile <= 1)):
                percentile = None
            areas[lane] = {
                "shotsAgainst": shots,
                "saves": saves,
                "goalsAgainst": goals,
                "savePctg": rate,
                "leaguePercentile": percentile,
            }
        if not areas:
            continue
        old = merged.get(str(goalie_id)) or {}
        old_stamp = utc_instant(old.get("published_at"))
        if old_stamp and published and old_stamp >= published:
            continue
        merged[str(goalie_id)] = {
            "areas": areas,
            "source": source,
            "published_at": profile.get("published_at"),
            "origin": "current_slate_goalie_edge",
        }
    return merged


def saved_player_hand(permanent, permanent_stamp, scouting, roster, as_of):
    """Recover sourced identity by player ID without borrowing hand from goal events."""
    rows = []
    for origin, evidence in (
        ("permanent_player_ledger", permanent.get("handedness_evidence") or []),
        ("saved_scouting_ledger", scouting.get("hands") or []),
        ("official_roster", [{
            "hand": roster.get("shoots"),
            "source": roster.get("shoots_source"),
            "published_at": roster.get("shoots_published_at"),
        }]),
    ):
        for row in evidence:
            hand = str(row.get("hand") or "").strip().upper()
            stamp = row.get("published_at")
            if origin == "permanent_player_ledger":
                stamp = stamp or permanent_stamp
            proof = dict(source=row.get("source"), published_at=stamp, origin=origin)
            if hand in {"L", "R"} and receipt(proof, as_of):
                rows.append((hand, proof))
    if not rows or len({hand for hand, _ in rows}) != 1:
        return "", {}
    return rows[0]


def signature(goal):
    action = route_value(goal, "finishingAction")
    if not action:
        action = {
            "wrist": "wrist", "snap": "snap", "slap": "slap",
            "backhand": "backhand", "tip-in": "deflection",
            "deflected": "deflection",
        }.get(route_value(goal, "officialShotType"), "")
    return (action, route_value(goal, "goalieTarget"))


def _assist_pair(goal):
    raw = goal.get("assistIds")
    listed = [eid(value) for value in raw if eid(value)] if isinstance(raw, list) else []
    first = eid(goal.get("assist1PlayerId")) or (listed[0] if listed else "")
    second = eid(goal.get("assist2PlayerId")) or (listed[1] if len(listed) > 1 else "")
    if second == first:
        second = ""
    return tuple(value for value in (first, second) if value)


def _goal_identity_payload(goal):
    return {k: v for k, v in goal.items() if k not in {
        "assist1PlayerId", "assist2PlayerId", "assistIds", "creatorIds",
        "assistEvidenceStatus", "assistEvidenceSource", "assistEvidencePublishedAt",
        "assistConflictPairs",
    }}


def _assist_evidence(goal, as_of):
    pair = _assist_pair(goal)
    if not pair:
        return {"status": "UNKNOWN", "assist_ids": []}
    source = goal.get("official_source") or goal.get("source")
    published = goal.get("observed_at") or goal.get("published_at")
    official_pbp = (
        isinstance(source, str)
        and (source.startswith("https://api-web.nhle.com/v1/gamecenter/")
             or source.startswith("https://api.nhle.com/v1/gamecenter/"))
        and source.endswith("/play-by-play")
    )
    proof = {"source": source, "published_at": published}
    if not official_pbp or not receipt(proof, as_of):
        return {"status": "PENDING", "assist_ids": list(pair)}
    return {
        "status": "SUPPORTED",
        "assist_ids": list(pair),
        "source": source,
        "published_at": published,
    }


def valid_goals(ledger, as_of, date):
    """Validate credited finishes while preserving the separately sourced assist chain.

    Changes to credited helpers do not contradict the scorer/goalie finish. If
    duplicate PBP observations disagree about the assist chain, retain the goal
    and mark only its creation evidence pending.
    """
    valid = {}
    contradictory = set()
    for raw_goal in ledger.get("historicalOfficialPbpEvents", []):
        goal = _goal_identity_payload(raw_goal)
        key = (eid(goal.get("gameId")), eid(goal.get("eventId")))
        if (goal.get("type") != "goal" or goal.get("credited") is not True
                or not all(key) or not eid(goal.get("shooterId"))
                or not isinstance(goal.get("date"), str) or goal["date"] >= date
                or goal.get("emptyNet") or not receipt(goal, as_of)):
            continue

        assist = _assist_evidence(raw_goal, as_of)
        if key not in valid:
            row = dict(goal)
            row["assist1PlayerId"] = assist["assist_ids"][0] if assist["assist_ids"] else None
            row["assist2PlayerId"] = assist["assist_ids"][1] if len(assist["assist_ids"]) > 1 else None
            row["assistIds"] = list(assist["assist_ids"])
            row["assistEvidenceStatus"] = assist["status"]
            if assist.get("source"):
                row["assistEvidenceSource"] = assist["source"]
                row["assistEvidencePublishedAt"] = assist["published_at"]
            valid[key] = row
            continue

        existing = valid[key]
        if _goal_identity_payload(existing) != goal:
            contradictory.add(key)
            continue
        if existing.get("assistEvidenceStatus") == "CONFLICT":
            continue

        old_ids = list(existing.get("assistIds") or [])
        new_ids = list(assist.get("assist_ids") or [])
        old_status = existing.get("assistEvidenceStatus")
        new_status = assist.get("status")

        if old_status == "SUPPORTED" and new_status == "SUPPORTED" and old_ids and new_ids:
            if old_ids == new_ids:
                continue
            if old_ids == new_ids[:len(old_ids)]:
                chosen = new_ids
            elif new_ids == old_ids[:len(new_ids)]:
                continue
            else:
                existing["assistEvidenceStatus"] = "CONFLICT"
                existing["assistIds"] = []
                existing["assist1PlayerId"] = None
                existing["assist2PlayerId"] = None
                existing["assistConflictPairs"] = [old_ids, new_ids]
                existing.pop("assistEvidenceSource", None)
                existing.pop("assistEvidencePublishedAt", None)
                continue
        elif new_status == "SUPPORTED" and new_ids:
            chosen = new_ids
        else:
            continue

        existing["assistIds"] = list(chosen)
        existing["assist1PlayerId"] = chosen[0] if chosen else None
        existing["assist2PlayerId"] = chosen[1] if len(chosen) > 1 else None
        existing["assistEvidenceStatus"] = "SUPPORTED"
        existing["assistEvidenceSource"] = assist.get("source")
        existing["assistEvidencePublishedAt"] = assist.get("published_at")

    return [g for key, g in valid.items() if key not in contradictory], sorted(contradictory)


def goal_id(goal):
    return (eid(goal.get("gameId")), eid(goal.get("eventId")))


def goal_creation_evidence(goal, as_of, scorer_id):
    """Trace creation on the exact credited goal; historical helpers need not be on today's unit."""
    if not goal or not all(goal_id(goal)) or not receipt(goal, as_of):
        return {"status": "UNKNOWN", "kind": "exact_credited_goal_event_unavailable",
                "goal_event_ids": [list(goal_id(goal))] if goal else [], "setup_player_ids": []}

    assist_status = goal.get("assistEvidenceStatus", "UNKNOWN")
    if assist_status == "CONFLICT":
        return {"status": "PENDING", "kind": "credited_assist_conflict",
                "goal_event_ids": [list(goal_id(goal))], "setup_player_ids": []}
    if assist_status == "PENDING" and goal.get("assistIds"):
        return {"status": "PENDING", "kind": "assist_source_receipt_unverified",
                "goal_event_ids": [list(goal_id(goal))], "setup_player_ids": []}

    assist_ids = [eid(value) for value in goal.get("assistIds", [])
                  if eid(value) and eid(value) != eid(scorer_id)]
    if assist_status == "SUPPORTED" and assist_ids:
        return {
            "status": "SUPPORTED",
            "kind": "official_credited_assist_chain",
            "goal_event_ids": [list(goal_id(goal))],
            "setup_player_ids": assist_ids,
            "creator_player_ids": assist_ids,
            "source": goal.get("assistEvidenceSource"),
            "published_at": goal.get("assistEvidencePublishedAt"),
            "current_unit_membership_required": False,
        }

    self_created = (
        goal.get("selfCreated") is True
        or route_value(goal, "delivery") in {"self_created", "self_recovery", "own_rebound"}
        or route_value(goal, "opportunityOrigin") in {"self_created", "self_recovery", "own_rebound"}
    )
    self_source = (goal.get("selfCreatedSource") or goal.get("deliverySource")
                   or goal.get("annotation_source") or goal.get("source"))
    self_published = (goal.get("selfCreatedPublishedAt") or goal.get("deliveryPublishedAt")
                      or goal.get("published_at"))
    if self_created and receipt({"source": self_source, "published_at": self_published}, as_of):
        creator_ids = [eid(value) for value in (goal.get("creatorIds") or [])
                       if eid(value) and eid(value) != eid(scorer_id)]
        if not creator_ids and eid(scorer_id):
            creator_ids = [eid(scorer_id)]
        return {
            "status": "SUPPORTED",
            "kind": "documented_self_created_access",
            "goal_event_ids": [list(goal_id(goal))],
            "setup_player_ids": [],
            "creator_player_ids": creator_ids,
            "source": self_source,
            "published_at": self_published,
            "current_unit_membership_required": False,
        }

    return {
        "status": "UNKNOWN",
        "kind": "credited_goal_has_no_traced_creation_receipt",
        "goal_event_ids": [list(goal_id(goal))],
        "setup_player_ids": [],
    }


def scorer_goal_zone_alignment(route):
    """Use only credited goal events on the same action + net-entry route."""
    mechanism = (route.get("action"), route.get("target"))
    own = [e for e in route.get("scorer_goals", [])
           if all(mechanism) and signature(e) == mechanism and all(goal_id(e))]
    conceded = [e for e in route.get("goalie_goals", [])
                if all(mechanism) and signature(e) == mechanism and all(goal_id(e))]
    # A shared taxonomy is required. For any pair, compare explicit event zones
    # or compare both PBP coordinates; never substitute aggregate skater splits.
    def zone_map(events):
        by_basis = defaultdict(lambda: defaultdict(set))
        for e in events:
            if e.get("edgeArea") and e.get("edgeAreaSource"):
                by_basis["tracked_event"][normalize_lane(e["edgeArea"])].add(goal_id(e))
            if e.get("goalZone"):
                by_basis["credited_event_zone"][goal_zone(e)].add(goal_id(e))
            if e.get("shot_origin_xy") or e.get("shotOriginXY"):
                raw = {k: v for k, v in e.items() if k not in ("goalZone", "edgeArea")}
                zone = goal_zone(raw)
                if zone:
                    by_basis["pbp_goal_origin"][zone].add(goal_id(e))
        return by_basis

    scorer, goalie = zone_map(own), zone_map(conceded)
    comparisons = {basis: sorted(set(scorer[basis]) & set(goalie[basis]))
                   for basis in sorted(set(scorer) & set(goalie))}
    matched = sorted({zone for zones in comparisons.values() for zone in zones})
    pairs = [{"basis": basis, "zone": zone,
              "scorer_events": sorted(scorer[basis][zone]),
              "concession_events": sorted(goalie[basis][zone])}
             for basis, zones in comparisons.items() for zone in zones]
    return {
        "status": "ALIGNED" if matched else "CONTRADICTED" if comparisons else "UNKNOWN",
        "scorer_goal_zones": sorted({z for rows in scorer.values() for z in rows}),
        "target_goalie_conceded_goal_zones": sorted({z for rows in goalie.values() for z in rows}),
        "matched_goal_zones": matched,
        "sources": {"method": "CREDITED_GOALS_SAME_ACTION_NET_ENTRY_AND_ZONE"},
        "matched_zone_receipts": pairs,
        "scorer_goal_event_ids": sorted({goal_id(e) for e in own}),
        "goalie_concession_event_ids": sorted({goal_id(e) for e in conceded}),
    }


def evidence_axes(route):
    """Positive corroboration on one route; no cross-route or volume scoring."""
    axes = {}
    own_goals = route["scorer_goals"]
    goalie_goals = route["goalie_goals"]
    defense_goals = route["defense_goals"]

    def witness(axis, goals):
        ids = sorted({goal_id(e) for e in goals})
        if ids:
            axes[axis] = ids

    witness("same_net_entry_finish", [
        e for e in own_goals if route_value(e, "goalieTarget") == route["target"]])
    # G6 compares the opposing defense's credited concessions to the
    # shooter profile. It does not need to reuse G4's goalie event.
    witness("opponent_defense_concedes_to_matching_shooter_profile", defense_goals)
    witness("goalie_beaten_on_same_creation_route", [
        e for e in goalie_goals
        if route["creation"] and route["origin"]
        and route_value(e, "delivery") == route["creation"]
        and route_value(e, "opportunityOrigin") == route["origin"]])
    zone_alignment = scorer_goal_zone_alignment(route)
    for zone in zone_alignment["matched_goal_zones"]:
        axes[f"scorer_goal_zone_match:{zone}"] = True
    if route["facts"].get("shooting_orientation"):
        axes["same_handedness_as_target_goalie_concession"] = True
    return axes


def route_evidence_status(route):
    """Separate projected role ownership from evidence for creating the chance."""
    role = route.get("role_status", route.get("status"))
    if role == "projected_candidate" and (
        not route["facts"].get("puck_creation")
        or (route.get("creation_evidence") or {}).get("status") != "SUPPORTED"
    ):
        return "pending_creation"
    return role


def saved_g3_events(events, goalie, known, cutoff, day, profile_stamp):
    """Recover distinct prior G3 receipts only. Never create a G4/G9 shot."""
    from datetime import date as calendar
    try:
        if isinstance(profile_stamp, str) and len(profile_stamp) == 10:
            if calendar.fromisoformat(profile_stamp) >= min(calendar.fromisoformat(day), cutoff.date()):
                return {}
        elif not utc_instant(profile_stamp) or utc_instant(profile_stamp) > cutoff:
            return {}
    except ValueError:
        return {}
    recovered, conflicts = {}, set()
    for row in events:
        key = goal_id(row)
        shooter = eid(row.get("shooter_id") or row.get("shooterId"))
        if (not all(key) or key in known or not shooter
                or eid(row.get("goalie_id") or row.get("goalieId")) != goalie
                or not str(row.get("evidence_status", "")).lower().startswith("verified")
                or row.get("emptyNet") or row.get("credited") is False
                or row.get("source") != f"https://api-web.nhle.com/v1/gamecenter/{key[0]}/play-by-play"
                or any(k in row and (not utc_instant(row[k]) or utc_instant(row[k]) > cutoff)
                       for k in ("published_at", "observed_at"))):
            continue
        try:
            when = calendar.fromisoformat(row.get("date") or "")
        except (TypeError, ValueError):
            continue
        if when.isoformat() >= day or when.isoformat() > profile_stamp[:10]:
            continue
        hand = str(row.get("hand") or "").upper()
        pos = str(row.get("position") or "").upper()
        group = ("D" if pos in ("D", "DEFENSE", "DEFENSEMAN") else
                 "F" if pos in ("C", "L", "R", "LW", "RW", "F", "FORWARD") else None)
        if hand not in ("L", "R") or not group:
            continue
        evidence = (f"{hand}-{group}", shooter, when.isoformat())
        if key in recovered and recovered[key] != evidence:
            conflicts.add(key)
        recovered[key] = evidence
    return {key: value[0] for key, value in recovered.items() if key not in conflicts}


def chain_key(goal):
    return (*goal_id(goal), eid(goal.get("shooterId") or goal.get("shooter_id")),
            eid(goal.get("goalieId") or goal.get("goalie_id")), goal.get("date"))


def frozen_strengths(ledger, as_of, day):
    """Only join strength from the saved Ledger on exact historical identity."""
    index = defaultdict(dict)
    profile = ledger.get("permanent_player_profiles") or {}
    stamp = profile.get("as_of")
    if not isinstance(stamp, str):
        return index
    if len(stamp) == 10:
        # A date-only Ledger is safe only after that entire calendar day.
        if not utc_instant(stamp+"T00:00:00Z") or stamp >= min(day, as_of.date().isoformat()):
            return index
    elif not utc_instant(stamp) or utc_instant(stamp) > as_of:
        return index
    for row in profile.get("verified_goal_event_ledger") or []:
        key = chain_key(row)
        strength = row.get("strength")
        if strength == "SH":
            strength = "PK"
        if (not all(key) or not isinstance(key[-1], str) or key[-1] >= day
                or strength not in ("EV", "PP", "PK") or row.get("emptyNet")):
            continue
        source = row.get("official_source") or row.get("source")
        if source != f"https://api-web.nhle.com/v1/gamecenter/{key[0]}/play-by-play":
            continue
        if any(k in row and (not utc_instant(row[k]) or utc_instant(row[k]) > as_of)
               for k in ("published_at", "observed_at")):
            continue
        index[key][strength] = dict(source=source, ledger_as_of=stamp,
                                    published_at=row.get("published_at"))
    return index


def unit_chains(ledger, events, roster, as_of, day):
    """Separate prior primary-assist credits from any current receiving claim."""
    members = defaultdict(dict)
    counts = Counter((eid(p["game_id"]), eid(p["player_id"])) for p in roster)
    for p in roster:
        gid, pid = eid(p["game_id"]), eid(p["player_id"])
        if (counts[gid, pid] != 1 or p.get("mode") != "projected"
                or not receipt(p, as_of)):
            continue
        for unit in p.get("projected_units") or []:
            source = (p.get("unit_source_by_unit") or {}).get(unit)
            stamp = (p.get("unit_published_at_by_unit") or {}).get(unit)
            if p.get("projected_unit") == unit:
                source = source or p.get("unit_source")
                stamp = stamp or p.get("unit_published_at")
            proof = dict(source=source, published_at=stamp)
            if receipt(proof, as_of):
                members[gid, p["team"], unit][pid] = proof

    # Normalization can collapse a secondary-only credit into the first slot.
    # Require an explicit official primary ID on the underlying observation.
    primary = defaultdict(set)
    for raw in ledger.get("historicalOfficialPbpEvents", []):
        helper = eid(raw.get("assist1PlayerId"))
        if (helper and raw.get("credited") is True and raw.get("type") == "goal"
                and receipt(raw, as_of) and isinstance(raw.get("date"), str)
                and raw["date"] < day and not raw.get("emptyNet")
                and _assist_evidence(raw, as_of)["status"] == "SUPPORTED"):
            primary[goal_id(raw)].add(helper)
    documented = frozen_strengths(ledger, as_of, day)
    chains = defaultdict(list)
    for goal in events:
        event = goal_id(goal)
        strengths = documented.get(chain_key(goal), {})
        strength = goal.get("strength")
        if len(strengths) > 1 or (strength and strengths and strength not in strengths):
            continue
        strength = strength or next(iter(strengths), None)
        scorer = eid(goal.get("shooterId"))
        if (not scorer or strength not in ("EV", "PP") or goal.get("emptyNet")
                or not receipt(goal, as_of) or not isinstance(goal.get("date"), str)
                or not goal["date"] or goal["date"] >= day
                or goal.get("assistEvidenceStatus") != "SUPPORTED"):
            continue
        ids = goal.get("assistIds") or []
        if not ids or primary[event] != {eid(ids[0])} or scorer == eid(ids[0]):
            continue
        helper = eid(ids[0])
        proof = dict(source=goal.get("assistEvidenceSource"),
                     published_at=goal.get("assistEvidencePublishedAt"))
        if receipt(proof, as_of):
            if not goal.get("strength"):
                proof["strength_evidence"] = strengths[strength]
            chains[strength, scorer].append(dict(event=list(event), primary_id=helper,
                                                scorer_id=scorer, **proof))
    return members, chains


def projected_tendency(index, gid, team, unit, pid, seed):
    members, chains = index
    group = members.get((gid, team, unit), {})
    if pid not in group or not seed:
        return {}
    strength = unit.split(":")[0]
    credits = [dict(c, primary_unit=group[c["primary_id"]])
               for c in chains.get((strength, pid), [])
               if c["primary_id"] in group and c["event"][0] not in (gid, seed)]
    if not credits:
        return {}
    return {"receiver_tendency": dict(kind="prior_primary_assist_to_scorer",
            status="projected", unit=unit, scorer_unit=group[pid],
            excluded_seed_game=seed, credits=credits)}


def resolve_collectively(choices, established, record, *, whole_slate=False, dna_evidence=None,
                         require_integrated=False, situation_evidence=None):
    """Preserve each G8 finisher's evidence against its own matchup.

    Another player's finishing route is not a requirement. Only promote a
    matchup recipient the supplied scoring situations actually resolve.
    """
    def key(p):
        return (p["game_id"], p["player_id"])

    matchup_evidence = set()
    integrated_evidence = set()
    tendencies = set()
    same_situation = set()
    dna_linked_routes = defaultdict(list)
    for p, route, conclusion in established:
        alignment = scorer_goal_zone_alignment(route)
        # G7 must explain creation of the SAME credited finish whose action,
        # entry and release geometry actually match the target goalie's.
        # Otherwise separate G4 and G7 receipts do not prove one situation.
        creation = route.get("creation_evidence") or {}
        creation_goals = {tuple(map(str, g)) for g in creation.get("goal_event_ids", [])}
        integrated_pairs = [
            pair for pair in alignment["matched_zone_receipts"]
            if creation.get("status") == "SUPPORTED"
            and any(tuple(map(str, g)) in creation_goals for g in pair["scorer_events"])
        ]
        # A geometry match in a broader catalogue cannot override a known
        # contradiction on the explicitly sourced G0 area of the same goal.
        lane = normalize_lane(route.get("g0_lane"))
        conflicting_zones = {
            tuple(map(str, goal_id(e))) for e in route.get("scorer_goals", []) + route.get("goalie_goals", [])
            if lane and e.get("edgeAreaSource") and normalize_lane(e.get("edgeArea"))
            and normalize_lane(e.get("edgeArea")) != lane
        }
        joined_pairs = []
        for pair in integrated_pairs:
            scorer = [g for g in pair["scorer_events"]
                      if tuple(map(str, g)) in creation_goals - conflicting_zones]
            against = [g for g in pair["concession_events"]
                       if tuple(map(str, g)) not in conflicting_zones]
            if scorer and against:
                joined_pairs.append({**pair, "scorer_events": scorer, "concession_events": against})
        if joined_pairs and all(route["facts"].get(k) for k in (
                "shooting_orientation", "deployment", "defense", "puck_creation")):
            integrated_evidence.add(key(p))
            if dna_evidence is not None:
                dna_linked_routes[key(p)].append({**route, "goalie": str(p["goalie"])})
            if route.get("receiver_tendency"):
                tendencies.add(key(p))
            if situation_evidence and situation_evidence(route, joined_pairs):
                same_situation.add(key(p))
        axes = evidence_axes(route)
        if route["facts"]["shooting_orientation"]:
            axes["current_shooting_orientation"] = True
        if route["facts"]["deployment"]:
            axes["current_finishing_access"] = True
        if route["facts"]["independent_recipient"]:
            axes["individual_finishing_assignment"] = True
        # Credited own mechanism and opposing concession are explicit evidence,
        # not minimum requirements; partial and shared candidates stay in G9.
        if conclusion['scorer_owned_goal_events']:
            axes['credited_finisher_mechanism'] = conclusion['scorer_owned_goal_events']
        if conclusion['goalie_concession_events']:
            axes['opposing_goalie_mechanism'] = conclusion['goalie_concession_events']
        if route["facts"].get("puck_creation"):
            axes["G7_source_supported_puck_creation"] = True
        matchup_evidence.add(key(p))
        record(9, player=list(key(p)), route={"unit": route["unit"],
               "g0_shot_origin_lane": route.get("g0_lane"),
               "action": route["action"], "net_entry": route["target"],
               "creation": route["creation"], "origin": route["origin"],
               "defensive_breakdown": route.get("breakdown")},
               goal_zone_alignment=alignment,
               integrated_scoring_alignment=joined_pairs,
               corroboration=axes)

    by_id = {key(p): p for p in choices}
    grouped = defaultdict(set)
    for pid in by_id:
        grouped[pid[0]].add(pid)
    matchup_frontier_candidates = []
    # Preserve every native resolution and never force a subset into G10.
    supported = {}
    native = 0
    dna_choices = {}
    if dna_evidence is not None:
        from unrestricted.goal_scorer_dna_selection import unique_choice
        for gid, members in grouped.items():
            dna_choices[gid] = unique_choice(members & integrated_evidence, dna_linked_routes, dna_evidence)
    for gid, members in grouped.items():
        aligned = members & integrated_evidence
        if dna_choices.get(gid, (None, ()))[0] is not None or len(aligned) == 1 or (not require_integrated and not aligned and len(members & matchup_evidence) == 1):
            native += 1
        elif len(aligned) > 1 and len(aligned & tendencies) == 1:
            supported[gid] = next(iter(aligned & tendencies))
    if native + len(supported) > MAX_CORE:
        supported.clear()
    for gid, members in sorted(grouped.items()):
        # Keep every individual G8 survivor with its own matchup evidence.
        # Do not eliminate it for failing to replicate another player's route.
        frontier = sorted(members & matchup_evidence)
        integrated = sorted(members & integrated_evidence)
        winner = (integrated[0] if len(integrated) == 1 else frontier[0]
                  if not require_integrated and not integrated and len(frontier) == 1 else None)
        dna_winner, dna_proof = dna_choices.get(gid, (None, ()))
        if dna_winner is not None:
            record(9, dna_matchup_resolution=list(dna_winner),
                   previous_native_matchup_survivor=list(winner) if winner else None,
                   reason="unique source-backed Goal Scorer DNA on an already linked native scoring route",
                   goal_scorer_dna_receipts=dna_proof)
            winner = dna_winner
        if winner is None and gid in supported:
            winner = supported[gid]
            record(9, projected_unit_chain_resolution=list(winner),
                   reason="unique integrated route with separate prior primary-assist support")
        strongest = sorted(members & same_situation)
        if winner is None and len(strongest) == 1:
            winner = strongest[0]
            record(9, same_situation_resolution=list(winner),
                   reason="unique integrated scoring route with the same credited G0 geometry and manpower as the current unit")
        record(9, matchup_game_id=gid, matchup_frontier=[list(pid) for pid in frontier],
               integrated_alignment_candidates=[list(pid) for pid in integrated],
               matchup_survivor=list(winner) if winner else None,
               matchup_candidates=[list(pid) for pid in sorted(members)])
        if winner:
            matchup_frontier_candidates.append(winner)
        elif frontier:
            record(9, unresolved_matchup_boundary=[list(pid) for pid in frontier],
                   reason=("multiple matching, fully linked scoring situations" if integrated else
                           "partial situations retained; no uniquely linked scoring alignment"))
    selected_by_game = {}
    for pid in matchup_frontier_candidates:
        gid = pid[0]
        if gid not in selected_by_game:
            selected_by_game[gid] = pid
            record(9, core_candidate=list(pid), core_eligible=True,
                   core_eligibility_reason="undominated complete G2-G8 scoring route in its matchup",
                   slate_cross_game_elimination=False)
        else:
            record(9, core_candidate=list(pid), core_eligible=False,
                   core_eligibility_reason="another undominated matchup candidate already occupies this game",
                   slate_cross_game_elimination=False)
    selected = [selected_by_game[gid] for gid in sorted(selected_by_game)]
    record(9, selected_frontier=[list(pid) for pid in selected],
           reason="promote matchup recipients resolved by their own Ledger-supported scoring situation")
    return [by_id[pid] for pid in selected] if core_size_allowed(len(selected)) else []


def resolve_with_ledger_continuation(choices, routes, record, *, ledger, goal_events,
                                     g0_records, as_of, date, dna_evidence):
    """Resolve G9 using only new dated witnesses for the existing G8 routes."""
    if dna_evidence is None:
        return resolve_collectively(choices, routes, record, whole_slate=ledger.get("whole_slate") is True)
    from unrestricted.goal_scorer_dna import conflict_fields

    disputed = {"finishingAction", "finishing_action", "goalieTarget", "goalie_target",
                "edgeArea", "edge_area", "shot_origin_xy", "shotOriginXY"}
    anchors = {}
    for row in g0_records:
        goalie, lane = row.get("target_goalie"), row.get("target_shot_origin_zone")
        for comparison in row.get("edge_comparisons", []):
            if (comparison.get("goalie"), comparison.get("lane")) == (goalie, lane):
                sources = {tuple(map(str, e["event"])): (e["action"], e["target"])
                           for e in comparison.get("ledger_dna_concessions", [])
                           if len(e.get("event", [])) == 4 and e.get("action") and e.get("target")}
                if sources:
                    anchors[row["game_id"]] = sources
    stable_key = lambda e: (*goal_id(e), eid(e.get("shooterId")), eid(e.get("goalieId")))
    collected = {stable_key(e): e for e in goal_events}
    known_ids = {goal_id(e) for e in ledger.get("historicalOfficialPbpEvents", [])}
    permanent = ledger.get("permanent_player_profiles", {})
    indexed = defaultdict(list)
    target_keys = set().union(*(set(v) for v in anchors.values())) if anchors else set()
    for e in permanent.get("verified_goal_event_ledger", []):
        k = stable_key(e)
        if (k in target_keys and isinstance(e.get("date"), str) and e["date"] < date
                and not e.get("emptyNet") and not (conflict_fields(e) & disputed)
                and e.get("official_source") == f"https://api-web.nhle.com/v1/gamecenter/{k[0]}/play-by-play"
                and receipt(e, as_of)):
            indexed[k].append(e)

    def scope(add_verified):
        updated, recovered = [], set()
        for player, route, conclusion in routes:
            selected = anchors.get(player["game_id"])
            if not selected:
                updated.append((player, route, conclusion))
                continue
            sig = route["action"], route["target"]
            witnesses = [e for e in route["goalie_goals"]
                         if selected.get(stable_key(e)) == sig and not (conflict_fields(e) & disputed)]
            seen = {stable_key(e) for e in witnesses}
            if add_verified:
                for k, method in sorted(selected.items()):
                    if k in seen or method != sig:
                        continue
                    native = collected.get(k)
                    if native is not None:
                        if signature(native) != sig or conflict_fields(native) & disputed:
                            continue
                        evidence = native
                    else:
                        # Never reintroduce an invalid or conflicting native goal.
                        if k[:2] in known_ids:
                            continue
                        distinct = {(signature(e), tuple(e.get("shot_origin_xy") or ()),
                                     normalize_lane(e.get("edgeArea"))) for e in indexed.get(k, [])}
                        if len(distinct) != 1 or next(iter(distinct))[0] != sig:
                            continue
                        evidence = indexed[k][0]
                    witnesses.append(evidence)
                    recovered.add(k)
            facts = {**route["facts"], "goalie_concession": bool(witnesses)}
            audited = {**route, "goalie_goals": witnesses, "facts": facts}
            proof = {**conclusion, "goalie_concession_events": [list(goal_id(e)) for e in witnesses]}
            updated.append((player, audited, proof))
        return updated, recovered

    def evaluate(stage_routes, situation=None):
        steps = []
        selected = resolve_collectively(choices, stage_routes,
            lambda _gate, **row: steps.append(row),
            whole_slate=ledger.get("whole_slate") is True, dna_evidence=dna_evidence,
            require_integrated=True, situation_evidence=situation)
        return selected, steps

    def promoted(steps):
        return [r["matchup_survivor"] for r in steps if r.get("matchup_survivor")]

    initial_routes, _ = scope(False)
    selected, steps = evaluate(initial_routes)
    passes = [{"stage": "existing_g8_evidence", "promoted": promoted(steps)}]
    repaired_routes, recovered = scope(True)
    if recovered:
        selected, steps = evaluate(repaired_routes)
        passes.append({"stage": "exact_master_ledger_concessions",
                       "new_credited_events": [list(k) for k in sorted(recovered)],
                       "promoted": promoted(steps)})

    # Use the already-sourced scoring situation, not a rank or a comparison of
    # players. Require an exact tracked-area receipt, a G7 creation witness
    # already joined by the resolver, and matching documented scorer/goalie
    # manpower to the current G5 unit. No data is not a negative vote.
    strengths = frozen_strengths(ledger, as_of, date)
    def strength(e):
        values = set(strengths.get(chain_key(e), {}))
        observed = e.get("strength")
        if observed in ("EV","PP","PK","SH"):
            values.add("PK" if observed == "SH" else observed)
        return next(iter(values)) if len(values) == 1 else None
    def evidence(route, pairs):
        live = route["unit"].split(":", 1)[0]
        area = normalize_lane(route.get("g0_lane"))
        own = {goal_id(e): e for e in route["scorer_goals"]}
        against = {goal_id(e): e for e in route["goalie_goals"]}
        return any(pair["basis"] == "tracked_event" and pair["zone"] == area
                   and any(s in own and strength(own[s]) == live for s in pair["scorer_events"])
                   and any(g in against and strength(against[g]) == live for g in pair["concession_events"])
                   for pair in pairs) if live in ("EV","PP","PK") and area else False

    if any(r.get("unresolved_matchup_boundary") for r in steps):
        support = set()
        for player, route, _ in repaired_routes:
            aligned = scorer_goal_zone_alignment(route)
            creation = route.get("creation_evidence") or {}
            linked = {tuple(map(str, k)) for k in creation.get("goal_event_ids", [])}
            pairs = [{**p, "scorer_events": [e for e in p["scorer_events"] if e in linked]}
                     for p in aligned["matched_zone_receipts"]] if creation.get("status") == "SUPPORTED" else []
            if evidence(route, pairs):
                support.add((player["game_id"], player["player_id"]))
        incomplete = {r["matchup_game_id"] for r in steps if r.get("matchup_game_id") and not r.get("matchup_survivor")}
        if any(g in incomplete for g, _ in support):
            selected, steps = evaluate(repaired_routes, evidence)
            passes.append({"stage": "same_credited_scoring_situation",
                           "support": [list(k) for k in sorted(support)],
                           "promoted": promoted(steps)})

    for step in steps:
        record(9, **step)
    record(9, continuation={"passes": passes,
                            "unresolved_games_after_search": [
                                r["matchup_game_id"] for r in steps
                                if r.get("matchup_game_id") and not r.get("matchup_survivor")],
                            "stopped_at": "verified_distinct_evidence_exhausted",
                            "no_manual_promotion": True})
    return selected


def run(ledger, roster, date, *, apply_goal_scorer_dna=False):
    trace = {f"G{i}": {"responsibility": name, "records": []}
             for i, name in enumerate(GATES)}
    missing = []
    blocking_errors = []
    ledger_evidence_handoff = {"status": "NOT_RUN"}
    dna_context = None
    dna_by_candidate = {}
    dna_receipt = None

    def record(gate, **row):
        if dna_context and row.get("game_id") and row.get("player_id"):
            support = dna_by_candidate.get((row["game_id"], row["player_id"]))
            if support is not None:
                row["master_ledger_dna_event_refs"] = {
                    "skater": [e["event"] for e in support["skater_events"]],
                    "goalie": [e["event"] for e in support["goalie_events"]],
                }
        trace[f"G{gate}"]["records"].append(row)

    def issue(gate, reason, *, blocking=True, **keys):
        item = dict(gate=f"G{gate}", reason=reason, **keys)
        missing.append(item)
        if blocking:
            blocking_errors.append(item)

    as_of = utc_instant(ledger.get("as_of"))
    g0_as_of = utc_instant(ledger.get("g0_evidence_as_of")) or as_of
    permanent_profiles = ledger.get("permanent_player_profiles") or {}
    permanent_goalie_profiles = permanent_profiles.get("goalies", {})
    permanent_skater_profiles = permanent_profiles.get("skaters", {})
    games = ledger.get("games", [])
    mode = ledger.get("mode")
    contenders = []
    expected_games = []
    complete_game_ids = set()
    roles = defaultdict(set)
    if apply_goal_scorer_dna:
        from unrestricted.goal_scorer_dna import VERSION
        from unrestricted.ledger_dna_context import LedgerDNAContext, published_ready
        pregame = bool(as_of and games and all(utc_instant(g.get("start_utc"))
                       and as_of < utc_instant(g["start_utc"]) for g in games))
        dna_receipt = {"version": VERSION, "mode": "official_g0_g10", "pregame": pregame,
                       "master_ledger_source": permanent_profiles.get("published_source"),
                       "master_ledger_sha256": permanent_profiles.get("published_sha256"),
                       "evaluated": False}
        if pregame and g0_as_of <= as_of and published_ready(permanent_profiles):
            dna_context = LedgerDNAContext(permanent_profiles, {eid(g.get("game_id")) for g in games},
                                           g0_as_of, date)
        else:
            dna_receipt["reason"] = "A pregame snapshot and published Master Ledger receipt are required"
    if not as_of:
        issue(0, "timestamped snapshot required")
    if mode not in ("projected", "confirmed"):
        issue(0, "mode must be explicitly projected or confirmed")
    if not games:
        issue(0, "slate schedule missing")
    if as_of:
        slate = ledger.get("slate") or {}
        expected_games = [eid(v) for v in slate.get("game_ids", [])]
        actual_games = [eid(g.get("game_id")) for g in games]
        if (slate.get("date") != date or not receipt(slate, as_of)
                or not expected_games or "" in expected_games
                or len(set(expected_games)) != len(expected_games)
                or sorted(expected_games) != sorted(actual_games)):
            issue(0, "full scheduled slate coverage not established")
        goal_events, contradictions = valid_goals(ledger, as_of, date)
        if contradictions:
            issue(2, "conflicting credited goal records excluded from evidence", blocking=False, goal_ids=contradictions)
        goal_events = connect_goal_events(goal_events, ledgers_by_id(
            permanent_profiles, ledger.get("scouting_ledger") or {}, as_of))
        goal_events, ledger_evidence_handoff = enrich_official_goal_events(goal_events, as_of)
        goal_events, goal_creation_handoff = enrich_goal_creation_evidence(goal_events, as_of)
        ledger_evidence_handoff["goal_creation"] = goal_creation_handoff
        permanent_profiles = attach_ledger_events_to_profiles(permanent_profiles, goal_events)
        permanent_goalie_profiles = permanent_profiles.get("goalies", {})
        # Never resurrect a rejected or contradictory raw event via a saved card.
        known_g3 = {goal_id(e) for e in ledger.get("historicalOfficialPbpEvents", [])}
        known_g3.update(goal_id(e) for e in goal_events)
        recovered_g3 = {}
        permanent_skater_profiles = permanent_profiles.get("skaters", {})
        chain_index = (unit_chains(ledger, goal_events, roster, as_of, date)
                       if mode == "projected" else None)
        ids = Counter(eid(g.get("game_id")) for g in games)
        roster_keys = Counter((eid(p.get("game_id")), eid(p.get("team")), eid(p.get("player_id")))
                              for p in roster)
        saved_scouting = ledger.get("scouting_ledger") or {}
        zone_cutoff = g0_as_of if dna_context else as_of
        saved_zones = saved_goalie_zones(permanent_profiles, zone_cutoff, saved_scouting)
        collected_zones = ledger.get("goalie_edge_profiles") or {}
        if dna_context:
            collected_zones = {k: v for k, v in collected_zones.items() if k not in saved_zones}
        edge = merge_current_goalie_edge_profiles(saved_zones, collected_zones, zone_cutoff)
        for game in games:
            gid = eid(game.get("game_id"))
            cutoff = utc_instant(game.get("start_utc"))
            if (not gid or ids[gid] != 1 or game.get("date") != date or not cutoff
                    or (not ledger.get("whole_slate") and as_of >= cutoff) or not receipt(game, as_of)
                    or game.get("mode") != mode
                    or (mode == "confirmed" and game.get("confirmed") is not True)
                    or not game.get("home_team")
                    or not game.get("away_team") or game.get("home_team") == game.get("away_team")
                    or not game.get("home_goalie") or not game.get("away_goalie")
                    or game.get("home_goalie") == game.get("away_goalie")):
                issue(0, "unverified scheduled game evidence", game_id=gid)
                continue
            master = ledger.get("master_profiles", {})
            dna_used_for_target = False
            if dna_context:
                target, comparisons, dna_used_for_target = dna_context.g0(game, edge)
            else:
                target, comparisons = target_lane(game, edge)
            selected_side = target["side"] if target else None
            selected_lane = target["lane"] if target else None
            target_style_receipts = []
            if target:
                goalie_card = permanent_goalie_profiles.get(target["goalie"], {})
                # G2 reads both views already present on the goalie's Ledger
                # card: exact G0-lane concessions and the goalie-wide documented
                # scorer-archetype weakness categories. One exact-lane receipt
                # must not hide another weakness category shown on that card.
                target_style_receipts = concession_styles(
                    goalie_card, permanent_profiles, saved_scouting,
                    target["goalie"], selected_lane, as_of,
                )
                target_style_receipts += concession_styles(
                    goalie_card, permanent_profiles, saved_scouting,
                    target["goalie"], None, as_of,
                )
            record(0, target_archetype_receipts=target_style_receipts,
                   target_archetype_exact_labels=sorted({r["archetype"] for r in target_style_receipts
                                                         if r.get("lane_status", "EXACT") == "EXACT" and r.get("archetype")}),
                   target_goalie_profile_archetypes=sorted({r["archetype"] for r in target_style_receipts
                                                             if r.get("lane_status") == "GOALIE_PROFILE" and r.get("archetype")}),
                   target_archetype_pending=[r for r in target_style_receipts
                                             if r.get("lane_status") == "PENDING" or not r.get("archetype")],
                   game_id=gid, attacking_side=selected_side,
                   attacking_sides=[selected_side] if selected_side else [],
                   target_goalie=target["goalie"] if target else None,
                   target_shot_origin_zone=selected_lane,
                   selected_edge_evidence=target, edge_comparisons=comparisons,
                   goalie_edge_profiles={pid: edge.get(pid) for pid in
                       (eid(game["home_goalie"]), eid(game["away_goalie"]))},
                   master_profile_receipts={pid: master.get("goalies", {}).get(pid) for pid in
                       (eid(game["home_goalie"]), eid(game["away_goalie"]))},
                   permanent_goalie_profile_receipts={
                       pid: {
                           "name": permanent_goalie_profiles[pid].get("name"),
                           "primary_danger_band_vulnerability": permanent_goalie_profiles[pid].get("primary_danger_band_vulnerability"),
                           "ranked_danger_band_excess": permanent_goalie_profiles[pid].get("ranked_danger_band_excess"),
                           "verified_concessions_by_shooter_hand_position": permanent_goalie_profiles[pid].get("verified_concessions_by_shooter_hand_position"),
                           "hand_position_concession_event_count": permanent_goalie_profiles[pid].get("hand_position_concession_event_count"),
                           "zone_profile_as_of": (permanent_goalie_profiles[pid].get("latest_goalie_edge_zone_profile") or {}).get("as_of"),
                           "profile_sources": permanent_goalie_profiles[pid].get("profile_sources"),
                       }
                       for pid in (eid(game["home_goalie"]), eid(game["away_goalie"]))
                       if pid in permanent_goalie_profiles
                   },
                   master_ledger_dna_used_for_target=dna_used_for_target,
                   selection_basis=("saved Master Ledger goalie-zone weakness corroborated by credited finishing events"
                                    if dna_used_for_target else
                                    "saved Master Ledger goalie-zone weakness; no live source override"))
            if selected_side is None:
                issue(0, "Master Ledger decision has no sourced goalie weakness comparison", game_id=gid)
            for selected in ((selected_side,) if selected_side else ()):
                other = "home" if selected == "away" else "away"
                team = eid(game[f"{selected}_team"])
                opponent = eid(game[f"{other}_team"])
                goalie = eid(game[f"{other}_goalie"])
                expected = [eid(x) for x in game.get(f"{selected}_skater_ids", [])]
                roster_for_side = [p for p in roster if eid(p.get("game_id")) == gid
                                   and eid(p.get("team")) == team]
                roster_ids = {eid(p.get("player_id")) for p in roster_for_side}
                verified_roster = [p for p in roster_for_side if eid(p.get("player_id"))
                                   and p.get("player") and p.get("mode") == mode
                                   and (mode != "confirmed" or p.get("confirmed") is True)
                                   and receipt(p, as_of) and eid(p.get("goalie")) == goalie
                                   and roster_keys[(gid, team, eid(p["player_id"]))] == 1]
                observed = {eid(p["player_id"]) for p in verified_roster}
                complete = bool(expected) and len(set(expected)) == len(expected) and (
                    set(expected) == observed == roster_ids)
                ledger_profiled_ids = sorted(observed & set(permanent_skater_profiles))
                scouting_players = (ledger.get("scouting_ledger") or {}).get("skaters", {})
                scouting_fallback = {}
                for player_id in sorted(observed - set(ledger_profiled_ids)):
                    saved_player = scouting_players.get(player_id)
                    if not isinstance(saved_player, dict) or not saved_player.get("name"):
                        continue
                    scouting_fallback[player_id] = {
                        "player_id": player_id,
                        "name": saved_player["name"],
                        "sourced_hand_records": [r for r in saved_player.get("hands", [])
                                                 if receipt(r, as_of)],
                        "sourced_goal_ids": sorted({goal_id(r) for r in saved_player.get("goals", [])
                                                    if all(goal_id(r)) and receipt(r, as_of)}),
                        "profile_kind": "saved scouting record, not a permanent archetype",
                    }
                if dna_context:
                    for pid in observed:
                        dna_by_candidate[gid, pid] = dna_context.support(pid, goalie, selected_lane)
                record(1, game_id=gid, team=team, eligible_player_ids=sorted(observed), complete=complete,
                       **({"dna_profiles_checked": sorted(observed)} if dna_context else {}),
                       permanent_ledger_profile_count=len(ledger_profiled_ids),
                       permanent_ledger_profiled_player_ids=ledger_profiled_ids,
                       saved_scouting_profile_attachments=scouting_fallback,
                       unattached_profile_player_ids=sorted(
                           observed - set(ledger_profiled_ids) - set(scouting_fallback)))
                if not complete:
                    issue(1, "eligible skater census mismatch; the full G0-selected attacking pool is incomplete", game_id=gid)
                # Compare every verified skater on the G0-selected attacking side,
                # including players without a currently documented finishing route.
                eligible = [dict(p, game_id=gid, team=team, player_id=eid(p["player_id"]))
                            for p in verified_roster if eid(p["player_id"]) in expected]
                filtered = dict(ledger, opportunities=[
                    a for a in ledger.get("opportunities", [])
                    if eid(a.get("game_id")) == gid and eid(a.get("team")) == team
                    and a.get("mode") == mode and utc_instant(a.get("start_utc")) == cutoff],
                    deployments=[a for a in ledger.get("deployments", []) if a.get("mode") == mode])
                projections = current_routes(filtered, eligible, date)
                conceded = [e for e in goal_events if eid(e.get("goalieId")) == goalie]
                defense = [e for e in goal_events if eid(e.get("againstTeamId")) == opponent]

                def sourced_goal_hand(event):
                    raw = str(event.get("shooterHandedness") or "").strip().lower()
                    value = {"l": "left", "r": "right"}.get(raw, raw)
                    if value not in {"left", "right"} or not receipt(
                        {"source": event.get("shooterHandednessSource"),
                         "published_at": event.get("shooterHandednessPublishedAt")}, as_of
                    ):
                        return None
                    return value

                # Finish the independent G2 census before any G3 comparison.
                g2_candidates = []
                for p in eligible:
                    pid = p["player_id"]
                    identity = dict(game_id=gid, player_id=pid)
                    own = [e for e in goal_events if eid(e.get("shooterId")) == pid]
                    own_actions = sorted({signature(e)[0] for e in own if signature(e)[0]})
                    # An action by itself is not a natural scoring archetype.
                    # Preserve sourced context and shot origin for each credited goal.
                    contextual = []
                    for e in own:
                        action = signature(e)[0]
                        origin = e.get("shot_origin_xy")
                        creation = route_value(e, "opportunityOrigin")
                        delivery = route_value(e, "delivery")
                        spatial = (isinstance(origin, (list, tuple)) and len(origin) == 2
                                   and all(isinstance(v, (int, float)) for v in origin))
                        if action and (spatial or creation or delivery or route_value(e, "goalZone")):
                            contextual.append({
                                "goal_id": list(goal_id(e)), "action": action,
                                "shot_origin_xy": origin if spatial else None,
                                "creation": creation, "delivery": delivery,
                                "goal_zone": route_value(e, "goalZone"),
                                "source": e.get("source"),
                            })
                    research = ledger.get("g2_research_coverage", {}).get("players", {}).get(pid, {})
                    edge_profile = (ledger.get("skater_edge_profiles") or {}).get(pid) or {}
                    edge_areas = edge_profile.get("areas") if isinstance(edge_profile.get("areas"), dict) else {}
                    selected_edge_area = edge_areas.get(selected_lane) if selected_lane else None
                    edge_profile_status = edge_profile.get("status") or (
                        "AVAILABLE" if edge_areas else "MISSING_PENDING"
                    )
                    edge_profile_receipt = {
                        "status": edge_profile_status,
                        "source": edge_profile.get("source"),
                        "published_at": edge_profile.get("published_at"),
                        "scope": edge_profile.get("scope"),
                        "selected_g0_lane": selected_lane,
                        "selected_lane_own_goal_count": selected_edge_area.get("goals") if selected_edge_area else None,
                        "positive_goal_origin_areas": {
                            area: {"goals": row.get("goals"), "sog": row.get("sog")}
                            for area, row in edge_areas.items()
                            if isinstance(row, dict) and int(row.get("goals") or 0) > 0
                        },
                        "reason": edge_profile.get("reason"),
                        "verification_source": edge_profile.get("verification_source"),
                    }
                    archetype = {
                        "edge_goal_origin_profile": edge_profile_receipt,
                        "credited_goal_ids": [list(goal_id(e)) for e in own],
                        "finishing_actions": own_actions,
                        "net_entry_targets": sorted({signature(e)[1] for e in own if signature(e)[1]}),
                        "creation_deliveries": sorted({route_value(e, "delivery") for e in own
                                                       if route_value(e, "delivery")}),
                        "goal_zones": sorted({route_value(e, "goalZone") for e in own
                                              if route_value(e, "goalZone")}),
                        "contextual_finishes": contextual,
                        "research_receipt": research,
                        "master_profile_receipt": {"source": master.get("source"), "observed_at": master.get("observed_at"), "scope": master.get("scope"), "profile": master["skaters"][pid]} if pid in master.get("skaters", {}) else None,
                        "status": "documented_finishing_context" if contextual else "research_incomplete",
                    }
                    permanent_skater = permanent_skater_profiles.get(pid)
                    if permanent_skater:
                        archetype["permanent_player_ledger_profile"] = {
                            "name": permanent_skater.get("name"),
                            "position": permanent_skater.get("position"),
                            "position_group": permanent_skater.get("position_group"),
                            "shooting_hand": permanent_skater.get("shooting_hand"),
                            "handedness_evidence": permanent_skater.get("handedness_evidence", []),
                            "derived_scoring_archetype": permanent_skater.get("derived_scoring_archetype"),
                            "documented_archetype_labels": permanent_skater.get("documented_archetype_labels", []),
                            "documented_archetype_evidence": permanent_skater.get("documented_archetype_evidence", []),
                            "observed_finishing_actions": permanent_skater.get("observed_finishing_actions", {}),
                            "observed_shot_types": permanent_skater.get("observed_shot_types", {}),
                            "rebound_goal_count": permanent_skater.get("rebound_goal_count", 0),
                            "goal_event_ids": [
                                [str(e.get("gameId")), str(e.get("eventId"))]
                                for e in permanent_skater.get("goal_events", [])
                            ],
                            "profile_sources": permanent_skater.get("profile_sources", {}),
                        }
                    # No missing-data elimination: an evidence gap must be
                    # explicit and must not be reported as a documented mismatch.
                    known = profile_labels(
                        {**(permanent_skater or {}), "as_of": permanent_profiles.get("as_of")},
                        saved_scouting.get("skaters", {}).get(pid, {}), as_of,
                    )
                    lookup = archetype_decision(known, target_style_receipts)
                    archetype.update(lookup)
                    g2_decision = lookup["decision"]
                    g2_pass = g2_decision == "PASS"
                    record(2, **identity, decision=g2_decision,
                           advanced=g2_pass, shooter_archetype=archetype,
                           edge_profile_status=edge_profile_status,
                           independent_of_target_goalie=True)
                    if g2_pass:
                        g2_candidates.append((p, own, own_actions, edge_profile))
                    elif g2_decision == "PENDING":
                        issue(2, "candidate scorer archetype or exact target-goalie concession annotation is unresolved",
                              player_id=pid, game_id=gid, blocking=False)
                for p, own, own_actions, edge_profile in g2_candidates:
                    pid = p["player_id"]
                    identity = dict(game_id=gid, player_id=pid)

                    # G3 — use the permanent ledger's exact shooter hand + F/D
                    # concession buckets for the G0 target goalie. A hand-only match
                    # is not sufficient to pass this gate.
                    permanent_skater = permanent_skater_profiles.get(pid, {})
                    permanent_goalie = permanent_goalie_profiles.get(goalie, {})
                    raw_hand, hand_row = saved_player_hand(
                        permanent_skater, permanent_profiles.get("as_of"),
                        saved_scouting.get("skaters", {}).get(pid, {}), p, as_of,
                    )
                    handedness = {"L": "left", "R": "right"}.get(raw_hand, "")
                    hand_source = hand_row.get("source")
                    hand_published_at = hand_row.get("published_at")
                    hand_receipt = bool(handedness and hand_source)
                    raw_position = str(permanent_skater.get("position") or "").upper()
                    raw_group = str(permanent_skater.get("position_group") or "").lower()
                    position_code = (
                        "D" if raw_group in {"defense", "d"} or raw_position in {"D", "DEFENSE", "DEFENSEMAN"}
                        else "F" if raw_group in {"forward", "f"} or raw_position in {"C", "L", "R", "LW", "RW", "F", "FORWARD"}
                        else None
                    )
                    hand_code = "L" if handedness == "left" else "R" if handedness == "right" else None
                    bucket = f"{hand_code}-{position_code}" if hand_code and position_code else None
                    saved_target_counts = permanent_goalie.get("verified_concessions_by_shooter_hand_position", {})
                    target_raw_event_count = int(permanent_goalie.get("hand_position_concession_event_count") or 0)
                    ledger_events = permanent_goalie.get("hand_position_concession_events", [])

                    def event_position_code(event):
                        raw_group = str(event.get("position_group") or "").lower()
                        value = str(event.get("position") or "").upper()
                        if raw_group in {"defense", "d"} or value in {"D", "DEFENSE", "DEFENSEMAN"}:
                            return "D"
                        if raw_group in {"forward", "f"} or value in {"C", "L", "R", "LW", "RW", "F", "FORWARD"}:
                            return "F"
                        return None

                    # Build the target-goalie concession matrix from the complete
                    # official credited-goal event set, joining scorer IDs to the
                    # permanent player ledger for F/D identity. This expands the
                    # curated saved trace without inventing position from shot type.
                    concession_hands = [(e, sourced_goal_hand(e)) for e in conceded]
                    concession_hand_counts = Counter(h for _, h in concession_hands if h)
                    derived_counts = Counter()
                    derived_events_by_bucket = defaultdict(list)
                    unclassified_position_events = []
                    for event, event_hand in concession_hands:
                        scorer_id = eid(event.get("shooterId"))
                        scorer_profile = (
                            permanent_skater_profiles.get(scorer_id)
                            or master.get("skaters", {}).get(scorer_id, {})
                        )
                        event_code = event_position_code(scorer_profile)
                        if event_hand and event_code:
                            event_hand_code = "L" if event_hand == "left" else "R"
                            event_bucket = f"{event_hand_code}-{event_code}"
                            derived_counts[event_bucket] += 1
                            derived_events_by_bucket[event_bucket].append(event)
                        else:
                            unclassified_position_events.append(event)

                    # Partial PBP coverage must not erase a verified Ledger bucket.
                    if goalie not in recovered_g3:
                        recovered_g3[goalie] = saved_g3_events(
                            ledger_events, goalie, known_g3, as_of, date, permanent_profiles.get("as_of"))
                    additions = recovered_g3[goalie]
                    if derived_counts:
                        target_counts = dict(derived_counts + Counter(additions.values()))
                    else:
                        # Saved aggregate counts already include the saved events.
                        target_counts = dict(saved_target_counts)
                        for group, count in Counter(additions.values()).items():
                            target_counts[group] = max(count, int(target_counts.get(group) or 0))
                    recovered_ids = sorted(k for k, v in additions.items() if v == bucket)
                    target_verified_event_count = sum(int(value or 0) for value in target_counts.values())
                    ledger_verified_events = [
                        event for event in ledger_events
                        if str(event.get("evidence_status") or "").lower().startswith("verified")
                        and str(event.get("hand") or "").upper() == hand_code
                        and event_position_code(event) == position_code
                    ]
                    matching_events = derived_events_by_bucket.get(bucket, [])
                    if not matching_events:
                        matching_events = ledger_verified_events
                    matching_ledger_ids = {goal_id(event) for event in matching_events}
                    if derived_counts:
                        matching_ledger_ids = {goal_id(e) for e in derived_events_by_bucket.get(bucket, [])}
                    matching_ledger_ids.update(recovered_ids)
                    concession_hand_position_counts = dict(target_counts)

                    if not hand_receipt or not position_code or not bucket:
                        hand_decision = "PENDING"
                        hand_matches = []
                        reason = "candidate hand or forward/defense identity is not documented in the permanent ledger or current official roster"
                    elif int(target_counts.get(bucket, 0) or 0) > 0:
                        hand_decision = "PASS"
                        hand_matches = list(derived_events_by_bucket.get(bucket, []))
                        if not hand_matches:
                            hand_matches = [
                                event for event, event_hand in concession_hands
                                if event_hand == handedness and (
                                    goal_id(event) in matching_ledger_ids
                                )
                            ]
                        reason = ("verified saved goalie concession matches shooter hand and position"
                                  if recovered_ids and not hand_matches else
                                  "official credited-goal events joined to permanent scorer profiles document the same shooter hand + F/D bucket")
                    elif target_verified_event_count > 0 and not unclassified_position_events:
                        hand_decision = "ELIMINATED"
                        hand_matches = []
                        reason = "complete classified target-goalie credited-goal sample has no concession in this candidate's hand + F/D bucket"
                    elif target_verified_event_count > 0 or target_raw_event_count > 0 or unclassified_position_events:
                        hand_decision = "PENDING"
                        hand_matches = []
                        reason = "target-goalie sample contains unclassified scorer-position events; this bucket cannot be ruled out yet"
                    else:
                        hand_decision = "PENDING"
                        hand_matches = []
                        reason = "target-goalie hand/position concession evidence is not yet recorded"

                    handedness_supported = hand_decision == "PASS"
                    record(3, **identity, decision=hand_decision,
                           advanced=handedness_supported, shoots=handedness,
                           position_group=position_code, hand_position_bucket=bucket,
                           source=hand_source,
                           hand_evidence_origin=hand_row.get("origin"),
                           published_at=hand_published_at,
                           player_goal_handedness=sorted({h for e in own if (h := sourced_goal_hand(e))}),
                           opposing_goalie_concession_handedness=sorted(concession_hand_counts),
                           target_goalie_credited_goals_by_hand=dict(concession_hand_counts),
                           target_goalie_credited_goals_by_hand_position=concession_hand_position_counts,
                           saved_permanent_ledger_hand_position_counts=saved_target_counts,
                           target_goalie_hand_position_event_count=target_verified_event_count,
                           target_goalie_raw_hand_position_event_count=target_raw_event_count,
                           target_goalie_unclassified_position_event_count=len(unclassified_position_events),
                           matching_concession_event_ids=[list(goal_id(e)) for e in hand_matches],
                           **({"recovered_ledger_event_ids": [list(k) for k in recovered_ids]}
                              if recovered_ids else {}),
                           matching_permanent_ledger_event_ids=sorted([list(x) for x in matching_ledger_ids]),
                           permanent_goalie_profile_source=permanent_goalie.get("profile_sources"),
                           permanent_skater_profile_source=permanent_skater.get("profile_sources"),
                           handedness_decision_basis="permanent player ledger: target-goalie concessions split by shooter hand and forward/defense; hand-only match cannot pass",
                           hand_matches_target_goalie_concession=handedness_supported,
                           reason=reason)
                    if hand_decision == "PENDING":
                        issue(3, "target-goalie hand/position concession evidence must be collected",
                              blocking=False, player_id=pid, game_id=gid, goalie_id=goalie)
                    if not handedness_supported:
                        continue

                    # G4 matches the scorer's finishing action to goalie concessions.
                    # Keep prior shot origin as context, never as an eligibility test.
                    # G3 already owns shooter-hand/position matching. G4 must
                    # read the target goalie's full credited-goal mechanism and
                    # net-entry concessions, not re-filter them through G3's hand
                    # subset and accidentally discard independently documented
                    # goalie weaknesses.
                    goalie_routes = sorted({
                        signature(e) for e in conceded if all(signature(e))
                    })
                    lane_evidence = selected_lane_goal_evidence(edge_profile, selected_lane, as_of)
                    if dna_context and lane_evidence["decision"] != "PASS":
                        # When an aggregate is missing or older than the exact
                        # credited goal, use the dated own event in the same lane.
                        month = int(date[5:7])
                        season = int(date[:4]) - (month < 7)
                        aggregate_date = str(lane_evidence.get("published_at") or "")[:10]
                        exact = [e for e in dna_context.own_lane_goals(pid, selected_lane, own_actions)
                                 if e["date"] >= f"{season}-07-01"
                                 and (lane_evidence["decision"] == "PENDING" or e["date"] > aggregate_date)
                                 and tuple(e["event"][:2]) in {goal_id(goal) for goal in own}]
                        if exact:
                            lane_evidence = {**lane_evidence, "decision": "PASS",
                                             "own_credited_goals_in_g0_lane": len(exact),
                                             "ledger_dna_credited_goals": exact,
                                             "prior_aggregate": lane_evidence,
                                             "reason": "Master Ledger documents exact credited own goals in the selected lane"}
                    lane_evidence["context_only"] = True
                    if not goalie_routes:
                        record(4, **identity, decision="PENDING", advanced=False,
                               selected_g0_lane=selected_lane,
                               skater_edge_lane_evidence=lane_evidence,
                               reason="target-goalie finishing-action/net-entry concessions not documented")
                        issue(4, "target-goalie finishing-mechanism evidence must be collected",
                              blocking=False, player_id=pid, game_id=gid, goalie_id=goalie)
                        continue

                    aligned_mechanisms = [
                        {"action": action, "target": target,
                         "g0_shot_origin_lane": selected_lane,
                         "skater_edge_lane_goal_count": lane_evidence.get("own_credited_goals_in_g0_lane"),
                         "goalie_goal_ids": [list(goal_id(e)) for e in conceded
                                             if signature(e) == (action, target)],
                         "scorer_goal_ids": [list(goal_id(e)) for e in own
                                             if signature(e)[0] == action]}
                        for action, target in goalie_routes if action in own_actions
                    ]
                    g4_pass = bool(aligned_mechanisms)
                    record(4, **identity, decision="PASS" if g4_pass else "ELIMINATED",
                           advanced=g4_pass, player_actions=own_actions,
                           selected_g0_lane=selected_lane,
                           skater_edge_lane_evidence=lane_evidence,
                           target_goalie_concessions=[
                               {"action": action, "target": target}
                               for action, target in goalie_routes
                           ],
                           aligned_mechanisms=aligned_mechanisms,
                           no_head_to_head_requirement=True,
                           g3_hand_filter_not_reused_for_g4=True,
                           g4_concession_scope="all_target_goalie_credited_concessions",
                           lane_and_action_and_net_entry_are_separate_fields=True)
                    if not g4_pass:
                        continue
                    aligned_keys = {(x["action"], x["target"]) for x in aligned_mechanisms}

                    # G5 — today's RotoWire deployment must put the candidate into
                    # a unit carrying one of the aligned scoring situations.
                    player_routes = projections[(gid, team, pid)]
                    access_routes = []
                    for route in player_routes:
                        play = route["play"]
                        action = route_value(play, "action")
                        target = route_value(play, "goalie_target")
                        if not play.get("unit"):
                            continue
                        if play.get("role_projection_method") == (
                            "HISTORICAL_CREDITED_GOAL_CHAIN_JOINED_TO_DATED_PROJECTED_LINE_UNIT"
                        ):
                            # The old goal proves the action and role, not where
                            # tonight's goalie is beaten. Carry G4's independently
                            # evidenced target into the current deployment route.
                            for aligned_action, aligned_target in sorted(aligned_keys):
                                if aligned_action == action:
                                    access_routes.append(dict(route, play=dict(
                                        play, historical_net_entry_target=target,
                                        goalie_target=aligned_target,
                                        g0_shot_origin_lane=selected_lane)))
                        elif (action, target) in aligned_keys:
                            access_routes.append(dict(route, play=dict(
                                play, g0_shot_origin_lane=selected_lane)))
                    g5_pass = bool(access_routes)
                    record(5, **identity, decision="PASS" if g5_pass else "ELIMINATED",
                           advanced=g5_pass, entering_routes=len(player_routes),
                           advancing_routes=len(access_routes),
                           current_access=[{
                               "unit": route["play"].get("unit"),
                               "candidate_role": route.get("candidate_role"),
                               "action": route_value(route["play"], "action"),
                               "target": route_value(route["play"], "goalie_target"),
                               "historical_net_entry_target": route["play"].get("historical_net_entry_target"),
                               "g0_shot_origin_lane": route["play"].get("g0_shot_origin_lane"),
                               "deployment_source": route["play"].get("deployment_source"),
                               "source": route["play"].get("source"),
                               "published_at": route["play"].get("published_at"),
                           } for route in access_routes])
                    if not g5_pass:
                        continue

                    # G6 owns team defense. Check who this defense
                    # concedes to, not how an old play began. G3/G4 already
                    # established shooting hand and goalie fit; preserve the
                    # surviving route and look for a defense-side witness.
                    defense_rows = [
                        (e, signature(e)[0], sourced_goal_hand(e)) for e in defense
                    ]
                    defense_routes = []
                    incomplete_routes = []
                    for route in access_routes:
                        action = route_value(route["play"], "action")
                        defense_fit = [
                            e for e, event_action, event_hand in defense_rows
                            if event_action == action and event_hand == handedness
                        ]
                        if defense_fit:
                            defense_routes.append((route, defense_fit))
                            continue
                        # An event already known to differ on either field
                        # cannot support this alignment. Other unclassified
                        # events are unknown, not negative comparisons.
                        if not defense_rows or any(
                            event_action in ("", action) and event_hand in (None, handedness)
                            and (not event_action or not event_hand)
                            for _, event_action, event_hand in defense_rows
                        ):
                            incomplete_routes.append(action)
                    g6_pass = bool(defense_routes)
                    g6_decision = ("PASS" if g6_pass else
                                   "PENDING" if incomplete_routes else "ELIMINATED")
                    record(6, **identity, decision=g6_decision,
                           advanced=g6_pass, entering_routes=len(access_routes),
                           advancing_routes=len(defense_routes),
                           opponent=opponent, pending_actions=sorted(set(incomplete_routes)),
                           defensive_support=[{
                               "archetype_action": route_value(route["play"], "action"),
                               "shooter_hand": handedness,
                               "goal_event_ids": [list(goal_id(e)) for e in witnesses],
                               "sources": sorted({e["source"] for e in witnesses}),
                           } for route, witnesses in defense_routes])
                    if not g6_pass:
                        continue

                    # G7 traces the exact credited goal's creation chain. Official
                    # assist IDs are historical setup evidence; the assister need not
                    # appear on today's unit. G7 is non-blocking: unknown stays pending
                    # and does not erase a route that can still be resolved at G8/G9.
                    creation_routes = []
                    for route, defense_fit in defense_routes:
                        if route.get("candidate_role") != "finisher":
                            continue
                        play = route["play"]
                        goal_ref = play.get("historical_goal_reference") or {}
                        key = (eid(goal_ref.get("gameId")), eid(goal_ref.get("eventId")))
                        action = route_value(play, "action")
                        exact_goal = next((
                            e for e in own
                            if all(key) and goal_id(e) == key
                            and signature(e)[0] == action
                            and eid(e.get("shooterId")) == pid
                        ), None)
                        creation_evidence = goal_creation_evidence(exact_goal, as_of, pid)
                        creation_fit = [exact_goal] if creation_evidence["status"] == "SUPPORTED" else []
                        route_with_creation = dict(
                            route,
                            historical_assist_player_ids=creation_evidence.get("setup_player_ids", []),
                            creation_evidence=creation_evidence,
                        )
                        creation_routes.append((route_with_creation, defense_fit, creation_fit, creation_evidence))
                    g7_supported = sum(1 for _, _, _, evidence in creation_routes
                                       if evidence.get("status") == "SUPPORTED")
                    g7_pending = sum(1 for _, _, _, evidence in creation_routes
                                     if evidence.get("status") != "SUPPORTED")
                    g7_decision = "PASS" if g7_supported else "PENDING"
                    record(7, **identity, decision=g7_decision,
                           advanced=bool(creation_routes), entering_routes=len(defense_routes),
                           advancing_routes=len(creation_routes), supported_routes=g7_supported,
                           pending_routes=g7_pending,
                           creation=[{
                               **evidence,
                               "current_unit_membership_required": False,
                           } for _, _, _, evidence in creation_routes])
                    if not creation_routes:
                        continue

                    # G8 independently confirms that the candidate owns the credited finish.
                    finishing_routes = []
                    g8_rows = []
                    for route, defense_fit, creation_fit, creation_evidence in creation_routes:
                        play = route["play"]
                        goal_ref = play.get("historical_goal_reference") or {}
                        credited_finisher = eid(goal_ref.get("scorerId"))
                        finishing_ids = {eid(x) for x in route.get("finishing_player_ids", [])}
                        is_finisher = (
                            route.get("candidate_role") == "finisher"
                            and pid in finishing_ids
                            and (not credited_finisher or credited_finisher == pid)
                            and route.get("status") in (
                                "recipient_identified", "shared_finishing_role", "projected_candidate"
                            )
                        )
                        tendency = {}
                        if (chain_index and is_finisher and creation_fit
                                and route.get("status") == "projected_candidate"):
                            tendency = projected_tendency(chain_index, gid, team, play["unit"],
                                                           pid, eid(goal_ref.get("gameId")))
                        g8_rows.append({
                            **tendency,
                            "candidate_role": route.get("candidate_role"),
                            "credited_finisher_id": credited_finisher or None,
                            "finishing_player_ids": sorted(finishing_ids),
                            "setup_player_ids": route.get("setup_player_ids", []),
                            "historical_assist_player_ids": route.get("historical_assist_player_ids", []),
                            "creation_evidence_status": creation_evidence.get("status"),
                            "decision": "PASS" if is_finisher else "ELIMINATED",
                        })
                        if is_finisher:
                            play_action = route_value(play, "action")
                            play_target = route_value(play, "goalie_target")
                            own_fit = [e for e in own if signature(e)[0] == play_action]
                            goalie_fit = [e for e in hand_matches
                                          if signature(e) == (play_action, play_target)]
                            origin = route_value(play, "opportunity_origin")
                            breakdown = route_value(play, "defensive_breakdown")
                            facts = {
                                "finisher_history": bool(own_fit),
                                "goalie_concession": bool(goalie_fit),
                                "shooting_orientation": handedness_supported,
                                "defense": bool(defense_fit),
                                "puck_creation": bool(creation_fit),
                                "deployment": bool(play.get("unit")),
                                "independent_recipient": route.get("status") == "recipient_identified",
                            }
                            finishing_routes.append(dict(
                                **tendency,
                                action=play_action, target=play_target,
                                g0_lane=selected_lane,
                                creation=route_value(play, "creation"), origin=origin,
                                breakdown=breakdown,
                                opponent_breakdowns=sorted({
                                    route_value(e, "defensiveBreakdown") for e in defense_fit
                                }),
                                facts=facts, status=route.get("status"),
                                unit=play.get("unit"), source=play.get("source"),
                                setup_status=route.get("setup_status"),
                                setup_player_ids=route.get("setup_player_ids", []),
                                historical_assist_player_ids=route.get("historical_assist_player_ids", []),
                                creation_evidence=creation_evidence,
                                finishing_player_ids=sorted(finishing_ids),
                                scorer_goals=own_fit, goalie_goals=goalie_fit,
                                defense_goals=defense_fit, creation_goals=creation_fit,
                            ))
                    g8_pass = bool(finishing_routes)
                    record(8, **identity, decision="PASS" if g8_pass else "ELIMINATED",
                           advanced=g8_pass, entering_routes=len(creation_routes),
                           advancing_routes=len(finishing_routes), ownership=g8_rows)
                    if not g8_pass:
                        continue

                    row = dict(p, routes=finishing_routes, opponent=opponent,
                               start_utc=game["start_utc"], pool_complete=complete,
                               confirmed=mode == "confirmed" and p.get("confirmed") is True)
                    contenders.append(row)
                if complete:
                    complete_game_ids.add(gid)
                if complete:
                    complete_game_ids.add(gid)

    # G9 is one collective interpretation of the complete, eligible candidate pool.
    # Evidence dimensions remain separate: an unknown handedness, defensive route,
    # or creation detail is not silently converted into a negative finding.
    # A candidate route can enter the collective comparison when today's sourced
    # deployment identifies a finishing role and at least one independent,
    # dated scorer-owned finish OR goalie concession supports the route. G9
    # retains partial routes as challengers; it does not convert unknowns to negatives.
    # Shared finishing assignments remain visible candidates; G8 does not impose
    # mandatory teammate exclusivity. G9 never truncates or ranks a pool by volume.
    candidate_routes = []
    choices_by_identity = {}
    collective_profiles = []
    for p in contenders:
        player_key = (str(p["game_id"]), str(p["player_id"]))
        route_rows = []
        for route in p["routes"]:
            facts = route["facts"]
            current_finishing_role = (
                facts["deployment"] and
                (route["status"] in ("recipient_identified", "shared_finishing_role") or
                 (mode == "projected" and route["status"] == "projected_candidate")) and
                p["player_id"] in {eid(x) for x in route["finishing_player_ids"]}
            )
            independent_route_evidence = (
                facts["finisher_history"] or facts["goalie_concession"]
            )
            developed = bool(
                p.get("pool_complete") and
                str(p["game_id"]) in complete_game_ids and
                current_finishing_role and independent_route_evidence
            )
            conclusion = {
                "action": route["action"],
                "goalie_target": route["target"],
                "current_role_status": route["status"],
                **({"receiver_tendency": route["receiver_tendency"]}
                   if route.get("receiver_tendency") else {}),
                "route_status": route_evidence_status(route),
                "gate_contributions": {
                    "G2_shooter_archetype": "SUPPORTED" if facts["finisher_history"] else "UNKNOWN",
                    "G3_handedness": "SUPPORTED" if facts["shooting_orientation"] else "UNKNOWN",
                    "G4_finishing_mechanism": (
                        "SUPPORTED" if facts["finisher_history"] and facts["goalie_concession"]
                        else "PARTIAL" if facts["finisher_history"] or facts["goalie_concession"]
                        else "UNKNOWN"
                    ),
                    "G5_deployment": "SUPPORTED" if facts["deployment"] else "UNKNOWN",
                    "G6_defensive_interaction": "SUPPORTED" if facts["defense"] else "UNKNOWN",
                    "G7_puck_creation": "SUPPORTED" if facts["puck_creation"] else "UNKNOWN",
                    "G8_finishing_ownership": (
                        "UNIQUE_ROLE" if route["status"] == "recipient_identified"
                        else "SHARED_ROLE_RETAINED" if route["status"] == "shared_finishing_role"
                        else "PROJECTED_ROLE_CANDIDATE" if route["status"] == "projected_candidate"
                        else "UNKNOWN"
                    ),
                },
                "scorer_owned_goal_events": [
                    [e.get("gameId"), e.get("eventId")] for e in route["scorer_goals"]
                ],
                "goalie_concession_events": [
                    [e.get("gameId"), e.get("eventId")] for e in route["goalie_goals"]
                ],
                "defensive_concession_events": [
                    [e.get("gameId"), e.get("eventId")] for e in route["defense_goals"]
                ],
                "puck_creation_events": [
                    [e.get("gameId"), e.get("eventId")] for e in route["creation_goals"]
                ],
                "puck_creation_setup_player_ids": route.get("historical_assist_player_ids", []),
                "puck_creation_evidence": route.get("creation_evidence"),
                "developed_for_collective_comparison": developed,
            }
            route_rows.append(conclusion)
            if developed:
                choices_by_identity[player_key] = p
                candidate_routes.append((p, route, conclusion))
        collective_profiles.append({
            "game_id": p["game_id"],
            "player_id": p["player_id"],
            "player": p["player"],
            "pool_complete": p.get("pool_complete") is True,
            "routes": route_rows,
            "cumulative_conclusion": (
                "HAS_SOURCE_SUPPORTED_CURRENT_FINISHING_ROUTE"
                if any(x["developed_for_collective_comparison"] for x in route_rows)
                else "RETAINED_IN_POOL_BUT_ROUTE_NOT_YET_ESTABLISHED"
            ),
        })

    choices = list(choices_by_identity.values())
    duplicate_players = len({p["player_id"] for p in choices}) != len(choices)
    if duplicate_players:
        issue(9, "same stable player identity appears in multiple games")
    comparison_records = []
    def compare_record(_gate, **row):
        comparison_records.append(row)
    # Compare all available evidence; report slate coverage independently.
    # G10 assembles exactly the names G9 selected.
    full_slate = bool(expected_games) and set(expected_games) == complete_game_ids
    full_slate = full_slate and not any(x['gate'] in ('G0', 'G1') for x in blocking_errors)
    dna_evidence = None
    if dna_context:
        from unrestricted.goal_scorer_dna import evaluate as evaluate_dna
        report = evaluate_dna(ledger, roster, {
            "engine": "unrestricted-g0-g10", "date": date, "as_of": ledger.get("as_of"),
            "pregame": True, "mode": mode, "games": games, "gate_trace": trace,
            "core": [], "matchup_survivors": [],
        }, shared_history=dna_context.history)
        dna_evidence = report["evidence"]
        dna_receipt.update(evaluated=True, input_sha256=report["input_sha256"],
                           implementation_sha256=report["implementation_sha256"],
                           evaluated_eligible_candidates=report["evaluated_post_g3"],
                           native_gate8_candidates=len(contenders),
                           gates_using_shared_context=[f"G{i}" for i in range(11)],
                           g0_corroborated_games=[
                               r["game_id"] for r in trace["G0"]["records"]
                               if r.get("master_ledger_dna_used_for_target")
                           ])
    selected = (resolve_with_ledger_continuation(
        choices, candidate_routes, compare_record, ledger=ledger, goal_events=goal_events,
        g0_records=trace["G0"]["records"], as_of=as_of, date=date, dna_evidence=dna_evidence)
        if choices else [])
    # Only annotate output after resolution. Keep all partial routes and G8 roles.
    for player in contenders:
        for route in player["routes"]:
            route["role_status"] = route["status"]
            route["status"] = route_evidence_status(route)
    matchup_survivors = [r["matchup_survivor"] for r in comparison_records
                         if r.get("matchup_survivor")]
    collective_frontier = [pid for r in comparison_records
                           for pid in r.get("selected_frontier", [])]
    resolved = core_size_allowed(len(selected)) and not duplicate_players
    if len(choices) < MIN_CORE:
        issue(9, "collective evidence currently identifies fewer than three distinct recipients",
              candidate_count=len(choices))
    elif not selected:
        reason = ("collective comparison returned fewer than three recipients"
                  if collective_frontier and len(collective_frontier) < MIN_CORE
                  and not any("unresolved_matchup_boundary" in r for r in comparison_records)
                  else "collective evidence remains incomparable at the Core cutoff; no arbitrary cutoff applied")
        issue(9, reason, candidate_count=len(choices), survivor_count=len(collective_frontier))
    record(9, evaluated=[[p["game_id"], p["player_id"]] for p in contenders],
           complete_pool_games=sorted(complete_game_ids), full_slate_coverage=full_slate,
           candidate_profiles=collective_profiles,
           supported=[[p["game_id"], p["player_id"]] for p in choices],
           matchup_survivors=matchup_survivors, collective_frontier=collective_frontier,
           selected=[[p["game_id"], p["player_id"]] for p in selected] if resolved else [],
           resolved=resolved,
           selection_policy="Evaluate each credited finishing situation against its target goalie and matchup. No teammate evidence requirement or manual fill.")
    if dna_receipt is not None:
        dna_receipt["matchup_decisions"] = [r["dna_matchup_resolution"] for r in comparison_records
                                           if "dna_matchup_resolution" in r]
        record(9, official_goal_scorer_dna=dna_receipt)
    trace["G9"]["records"].extend(comparison_records)
    core = selected if resolved else []
    record(10, player_ids=[p["player_id"] for p in core], assembled=bool(core),
           exact_G9_decisions_preserved=True,
           **({"master_ledger_dna_input_sha256": dna_receipt["input_sha256"],
               "master_ledger_dna_matchup_decisions": dna_receipt["matchup_decisions"]}
              if dna_context else {}))
    gate_progression = {
        f"G{i}": {
            "entered": len(trace[f"G{i}"]["records"]),
            "passed": sum(row.get("decision") == "PASS" for row in trace[f"G{i}"]["records"]),
            "eliminated": sum(row.get("decision") == "ELIMINATED" for row in trace[f"G{i}"]["records"]),
            "pending": sum(row.get("decision") == "PENDING" for row in trace[f"G{i}"]["records"]),
        }
        for i in range(2, 9)
    }
    return {"date": date, "slate_date": date, "as_of": ledger.get("as_of"),
            "stage": mode, "mode": mode, "core": core,
            "gate_progression": gate_progression,
            "eligible_player_count": sum(len(r.get("eligible_player_ids", [])) for r in trace["G1"]["records"]),
            "g8_survivor_count": len(contenders),
            "matchup_survivors": matchup_survivors, "collective_frontier": collective_frontier,
            "evaluation_window": "whole_slate" if ledger.get("whole_slate") else "pregame",
            "pregame": bool(as_of and games and all(utc_instant(x.get("start_utc")) and as_of < utc_instant(x["start_utc"]) for x in games)),
            "games": [{"game_id": eid(g.get("game_id")), "start_utc": g.get("start_utc"),
                       "confirmed": mode == "confirmed" and g.get("confirmed") is True}
                      for g in games],
            "gate_trace": trace, "missing_evidence": missing, "blocking_errors": blocking_errors, "evaluated": contenders,
            **({"goal_scorer_dna_receipt": dna_receipt} if dna_receipt is not None else {}),
            "ledger_evidence_handoff": ledger_evidence_handoff,
            "selection_status": "assembled" if core else "unresolved",
            "certified": bool(core) and not blocking_errors, "certification_scope": "source-backed supplied snapshot; not independently collected", "engine": "unrestricted-g0-g10"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ledger")
    parser.add_argument("roster")
    parser.add_argument("date")
    parser.add_argument("--apply-goal-scorer-dna", action="store_true")
    args = parser.parse_args()
    with open(args.ledger, encoding="utf-8") as f:
        ledger = json.load(f)
    with open(args.roster, encoding="utf-8") as f:
        roster = json.load(f)
    print(json.dumps(run(ledger, roster, args.date, apply_goal_scorer_dna=args.apply_goal_scorer_dna), indent=2))


if __name__ == "__main__":
    main()
