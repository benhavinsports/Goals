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
    from .unrestricted_blender import current_routes, goal_zone, route_value, utc_instant
except ImportError:  # direct CLI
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


def complete_scoring_play(player, route, season_start):
    """Join G6 and G7 receipts to the same scorer-owned G4 finish at G9.

    Compare source-compatible goal-origin zones only, not aggregate EDGE
    bins or a shot location assumed to be the puck's net-entry target.
    Historical setup stays historical; current access is the G5/G8 role.
    """
    def this_season(event):
        day = event.get("date")
        return isinstance(day, str) and day >= season_start

    def defense_zone(event, basis):
        if basis == "tracked_event":
            return normalize_lane(event["edgeArea"]) if event.get("edgeArea") and event.get("edgeAreaSource") else None
        if basis == "credited_event_zone":
            return goal_zone(event) if event.get("goalZone") else None
        if basis == "pbp_goal_origin" and (event.get("shot_origin_xy") or event.get("shotOriginXY")):
            return goal_zone({k: v for k, v in event.items() if k not in ("goalZone", "edgeArea")})
        return None

    alignment = scorer_goal_zone_alignment({
        **route, "scorer_goals": [e for e in route["scorer_goals"] if this_season(e)],
        "goalie_goals": [e for e in route["goalie_goals"] if this_season(e)],
    })
    creation = route.get("creation_evidence") or {}
    created_goals = ({tuple(e) for e in creation.get("goal_event_ids", ())}
                     if creation.get("status") == "SUPPORTED" else set())
    facts = route["facts"]
    current_role = bool(facts["deployment"] and route["unit"] and
                        player["player_id"] in route.get("finishing_player_ids", ()))
    defense = [e for e in route["defense_goals"] if this_season(e) and all(goal_id(e))]
    linked = []
    for match in alignment["matched_zone_receipts"]:
        scorer_events = sorted(created_goals.intersection(map(tuple, match["scorer_events"])))
        defense_events = sorted({goal_id(e) for e in defense
                                 if defense_zone(e, match["basis"]) == match["zone"]})
        if scorer_events and defense_events:
            linked.append({**match, "scorer_events": scorer_events, "defense_events": defense_events})
    return {
        "aligned_current_season_finish": alignment["status"] == "ALIGNED",
        "current_finishing_role": current_role,
        "handedness_supported": bool(facts["shooting_orientation"]),
        "linked_plays": linked,
        "complete": bool(current_role and facts["shooting_orientation"] and linked),
    }


def resolve_collectively(choices, established, record, *, whole_slate=False, season_start=None):
    """Choose a complete evidence frontier, never half of an unresolved boundary.

    A stronger profile must preserve every corroboration in the weaker player's
    independent routes and supply at least one additional direct corroboration
    across the comparison. No axis is assumed to outweigh another. A weaker
    profile's unknowns are not evidence the underlying mechanism is absent.
    """
    def key(p):
        return (p["game_id"], p["player_id"])

    profiles = defaultdict(list)
    for p, route, conclusion in established:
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
        # G4 scoring-mechanism identity is the finishing action plus
        # goalie net-entry target. G6 defensive interaction and G7 creation
        # remain independent corroboration axes; they must not be folded
        # into the G4 route key or they make different arrival paths
        # incomparable by construction.
        route_identity = (route["action"], route["target"])
        profiles[key(p)].append((route_identity, frozenset(axes)))
        record(9, player=list(key(p)), route={"unit": route["unit"],
               "action": route["action"], "net_entry": route["target"],
               "creation": route["creation"], "origin": route["origin"],
               "defensive_breakdown": route.get("breakdown")},
               goal_zone_alignment=scorer_goal_zone_alignment(route),
               corroboration=axes)

    def covers(a, b):
        # Different finishing mechanisms remain independent. Only the same
        # G4 action and net-entry identity can defeat a challenger here.
        return bool(a and b) and all(
            any(challenger_identity == winner_identity and challenger_axes <= winner_axes
                for winner_identity, winner_axes in a)
            for challenger_identity, challenger_axes in b
        )

    rivals = {key(p): set() for p in choices}
    by_id = {key(p): p for p in choices}
    for winner in rivals:
        for challenger in rivals:
            a, b = profiles[winner], profiles[challenger]
            if winner != challenger and covers(a, b) and not covers(b, a):
                rivals[challenger].add(winner)
                record(9, better_supported=list(winner), challenger=list(challenger),
                       reason="route corroboration covers the challenger and adds direct evidence",
                       supporting_axes=sorted(set().union(*(axes for _, axes in a))),
                       challenger_axes=sorted(set().union(*(axes for _, axes in b))))
    # Resolve matchup ownership separately using the exact same comparison
    # relation. A slate-wide challenger cannot revoke a local decision.
    grouped = defaultdict(set)
    for pid in rivals:
        grouped[pid[0]].add(pid)
    matchup_frontier_candidates = []
    for gid, members in sorted(grouped.items()):
        frontier = sorted(pid for pid in members if not (rivals[pid] & members))
        record(9, matchup_game_id=gid, matchup_frontier=[list(pid) for pid in frontier],
               matchup_survivor=list(frontier[0]) if len(frontier) == 1 else None,
               matchup_candidates=[list(pid) for pid in sorted(members)])
        # Unrestricted permits multiple independent finishers from one game.
        # Keep every undominated local frontier member for the slate-wide
        # comparison; never discard an entire game merely because its frontier
        # contains more than one candidate.
        matchup_frontier_candidates.extend(frontier)
    # Core eligibility requires both independent action capability and
    # target-goalie concession evidence, plus a match between the scorer's
    # actual credited-goal zone and the target goalie's actual conceded-goal
    # zone. Puck-creation origin is a separate G7 field and is not a zone.
    supported = set()
    complete_profiles = defaultdict(list)
    for pid in (rivals if season_start else matchup_frontier_candidates):
        matched = False
        for player, route, _ in established:
            if key(player) != pid:
                continue
            own = route["scorer_goals"]
            conceded = route["goalie_goals"]
            zone_alignment = scorer_goal_zone_alignment(route)
            direct_alignment = bool(zone_alignment["scorer_goal_event_ids"] and zone_alignment["goalie_concession_event_ids"])
            complete = conclusion.get("complete_scoring_play")
            if complete is None and season_start:
                complete = complete_scoring_play(player, route, season_start)
            core_eligible = (complete["complete"] if complete is not None else
                             direct_alignment and zone_alignment["status"] == "ALIGNED")
            if core_eligible:
                matched = True
                if complete is not None:
                    corroboration = {axis for axis in evidence_axes(route)
                                     if not axis.startswith("scorer_goal_zone_match:")}
                    if route["facts"].get("independent_recipient"):
                        corroboration.add("individual_finishing_assignment")
                    complete_profiles[pid].append(((route["action"], route["target"]),
                                                   frozenset(corroboration)))
            if zone_alignment["status"] == "CONTRADICTED":
                reason = "scorer credited-goal zone differs from target-goalie credited goals-against zones"
            elif zone_alignment["status"] == "UNKNOWN":
                reason = "no comparable credited-goal zone on this exact finishing action and net-entry target"
            else:
                reason = "scorer credited-goal zone matches target-goalie credited goals-against zone"
            if complete is not None:
                reason = ("current-season scoring situation is linked" if core_eligible else
                          "finish-and-zone evidence alone does not establish a complete scoring situation")
            record(9, core_candidate=list(pid), direct_capability_vulnerability_alignment=direct_alignment,
                   **({"complete_scoring_play": complete} if complete is not None else {}),
                   scorer_action_capability=bool(own), target_goalie_concession=bool(conceded),
                   action=route["action"], target_goalie_weakness_target=route["target"],
                   scorer_goal_events=[list(goal_id(e)) for e in own],
                   goalie_concession_events=[list(goal_id(e)) for e in conceded],
                   goal_zone_alignment=zone_alignment, core_eligible=core_eligible,
                   core_eligibility_reason=reason)
        if matched:
            supported.add(pid)
    if season_start:
        record(9, complete_play_candidates=[list(pid) for pid in sorted(supported)],
               season_start=season_start)
        # Different scoring plays compete as complete situations, not as the
        # same shot across the slate. Compare corroboration without weighting
        # or combining separate plays. Partial routes cannot suppress a complete one.
        def covers_situation(a, b):
            return all(
                any((a[0] != b[0] or route_a == route_b) and axes_b <= axes_a
                    for route_a, axes_a in complete_profiles[a])
                for route_b, axes_b in complete_profiles[b]
            )

        rivals = {pid: set() for pid in supported}
        for winner in sorted(supported):
            for challenger in sorted(supported):
                if winner != challenger and covers_situation(winner, challenger) and not covers_situation(challenger, winner):
                    rivals[challenger].add(winner)
                    record(9, better_complete_situation=list(winner),
                           challenger_complete_situation=list(challenger),
                           reason="a complete situation preserves the challenger corroboration and adds direct evidence")
    selected = []
    while supported:
        frontier = sorted(pid for pid in supported if not (rivals[pid] & supported))
        if not frontier or len(selected) + len(frontier) > 4:
            record(9, unresolved_boundary=[list(pid) for pid in frontier],
                   already_selected=[list(pid) for pid in selected])
            break
        selected.extend(frontier)
        record(9, selected_frontier=[list(pid) for pid in frontier],
               reason="compare direct finishing-route evidence without date or volume ranking")
        if len(selected) >= 3:
            break
        winners = set(frontier)
        supported.difference_update(winners | {pid for pid in supported if rivals[pid] & winners})
    return [by_id[pid] for pid in selected] if 3 <= len(selected) <= 4 else []


def run(ledger, roster, date):
    trace = {f"G{i}": {"responsibility": name, "records": []}
             for i, name in enumerate(GATES)}
    missing = []
    blocking_errors = []
    ledger_evidence_handoff = {"status": "NOT_RUN"}

    def record(gate, **row):
        trace[f"G{gate}"]["records"].append(row)

    def issue(gate, reason, *, blocking=True, **keys):
        item = dict(gate=f"G{gate}", reason=reason, **keys)
        missing.append(item)
        if blocking:
            blocking_errors.append(item)

    as_of = utc_instant(ledger.get("as_of"))
    permanent_profiles = ledger.get("permanent_player_profiles") or {}
    permanent_goalie_profiles = permanent_profiles.get("goalies", {})
    permanent_skater_profiles = permanent_profiles.get("skaters", {})
    games = ledger.get("games", [])
    mode = ledger.get("mode")
    contenders = []
    expected_games = []
    complete_game_ids = set()
    roles = defaultdict(set)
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
        permanent_skater_profiles = permanent_profiles.get("skaters", {})
        ids = Counter(eid(g.get("game_id")) for g in games)
        roster_keys = Counter((eid(p.get("game_id")), eid(p.get("team")), eid(p.get("player_id")))
                              for p in roster)
        saved_scouting = ledger.get("scouting_ledger") or {}
        edge = merge_current_goalie_edge_profiles(
            saved_goalie_zones(permanent_profiles, as_of, saved_scouting),
            ledger.get("goalie_edge_profiles") or {}, as_of,
        )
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
            target, comparisons = target_lane(game, edge)
            selected_side = target["side"] if target else None
            selected_lane = target["lane"] if target else None
            target_style_receipts = concession_styles(
                permanent_goalie_profiles.get(target["goalie"], {}), permanent_profiles,
                saved_scouting, target["goalie"], selected_lane, as_of,
            ) if target else []
            record(0, target_archetype_receipts=target_style_receipts,
                   target_archetype_exact_labels=sorted({r["archetype"] for r in target_style_receipts
                                                         if r.get("lane_status", "EXACT") == "EXACT" and r.get("archetype")}),
                   target_archetype_pending=[r for r in target_style_receipts
                                             if r.get("lane_status") != "EXACT" or not r.get("archetype")],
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
                   selection_basis="saved Master Ledger goalie-zone weakness; no live source override")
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
                record(1, game_id=gid, team=team, eligible_player_ids=sorted(observed), complete=complete,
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
                        g2_candidates.append((p, own, own_actions))
                    elif g2_decision == "PENDING":
                        issue(2, "candidate scorer archetype or exact target-goalie concession annotation is unresolved",
                              player_id=pid, game_id=gid, blocking=False)
                for p, own, own_actions in g2_candidates:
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

                    # Prefer the current official PBP + ledger-position join;
                    # retain the saved verified bucket counts as an independent
                    # cross-check/fallback when the event join has no coverage.
                    target_counts = dict(derived_counts) if derived_counts else dict(saved_target_counts)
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
                        reason = "official credited-goal events joined to permanent scorer profiles document the same shooter hand + F/D bucket"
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

                    # G4 — match the player's independent action capability to the
                    # target goalie's independently documented action + net-entry
                    # concessions. No skater-vs-same-goalie history is required.
                    goalie_routes = sorted({
                        signature(e) for e in hand_matches if all(signature(e))
                    })
                    aligned_mechanisms = [
                        {"action": action, "target": target,
                         "goalie_goal_ids": [list(goal_id(e)) for e in conceded
                                             if signature(e) == (action, target)],
                         "scorer_goal_ids": [list(goal_id(e)) for e in own
                                             if signature(e)[0] == action]}
                        for action, target in goalie_routes if action in own_actions
                    ]
                    if not goalie_routes:
                        record(4, **identity, decision="PENDING", advanced=False,
                               reason="target-goalie finishing-action/net-entry concessions not documented")
                        issue(4, "target-goalie finishing-mechanism evidence must be collected",
                              blocking=False, player_id=pid, game_id=gid, goalie_id=goalie)
                        continue
                    g4_pass = bool(aligned_mechanisms)
                    record(4, **identity, decision="PASS" if g4_pass else "ELIMINATED",
                           advanced=g4_pass, player_actions=own_actions,
                           target_goalie_concessions=[
                               {"action": action, "target": target}
                               for action, target in goalie_routes
                           ],
                           aligned_mechanisms=aligned_mechanisms,
                           no_head_to_head_requirement=True)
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
                                        goalie_target=aligned_target)))
                        elif (action, target) in aligned_keys:
                            access_routes.append(route)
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
                        g8_rows.append({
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
                                action=play_action, target=play_target,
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

    # Finish the per-player evidence handoff before the slate comparison.
    # G8 route ownership alone does not establish an aligned scoring play.
    # Incomplete teammates remain visible in the handoff audit, not G9 rivals.
    year, month, _ = map(int, date.split("-"))
    season_start = f"{year if month >= 9 else year - 1:04d}-09-01"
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
            play_evidence = complete_scoring_play(p, route, season_start) if developed else None
            admitted = bool(play_evidence and play_evidence["complete"])
            conclusion = {
                "complete_scoring_play": play_evidence,
                "action": route["action"],
                "goalie_target": route["target"],
                "current_role_status": route["status"],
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
                "developed_for_collective_comparison": admitted,
            }
            route_rows.append(conclusion)
            if admitted:
                choices_by_identity[player_key] = p
                candidate_routes.append((p, route, conclusion))
        collective_profiles.append({
            "game_id": p["game_id"],
            "player_id": p["player_id"],
            "player": p["player"],
            "pool_complete": p.get("pool_complete") is True,
            "routes": route_rows,
            "cumulative_conclusion": (
                "COMPLETE_CURRENT_SCORING_PLAY"
                if any(x["developed_for_collective_comparison"] for x in route_rows)
                else "PENDING_AT_G9_HANDOFF"
            ),
        })

    choices = list(choices_by_identity.values())
    handoff = {
        "g8_survivor_count": len(contenders),
        "g9_entered_count": len(choices),
        "pending_count": len(contenders) - len(choices),
        "players": collective_profiles,
    }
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
    selected = (resolve_collectively(choices, candidate_routes, compare_record,
                                     whole_slate=ledger.get('whole_slate') is True,
                                     season_start=season_start) if choices else [])
    matchup_survivors = [r["matchup_survivor"] for r in comparison_records
                         if r.get("matchup_survivor")]
    collective_frontier = [pid for r in comparison_records
                           for pid in r.get("selected_frontier", [])]
    resolved = 3 <= len(selected) <= 4 and not duplicate_players
    if len(choices) < 3:
        issue(9, "collective evidence currently identifies fewer than three distinct recipients",
              candidate_count=len(choices))
    elif not selected:
        reason = ("collective comparison returned fewer than three recipients"
                  if collective_frontier and len(collective_frontier) < 3
                  and not any("unresolved_boundary" in r for r in comparison_records)
                  else "collective evidence remains incomparable at the Core cutoff; no arbitrary cutoff applied")
        issue(9, reason, candidate_count=len(choices), survivor_count=len(collective_frontier))
    record(9, evaluated=[[p["game_id"], p["player_id"]] for p in choices],
           complete_pool_games=sorted(complete_game_ids), full_slate_coverage=full_slate,
           candidate_profiles=[p for p in collective_profiles if
                               (str(p["game_id"]), str(p["player_id"])) in choices_by_identity],
           supported=[[p["game_id"], p["player_id"]] for p in choices],
           matchup_survivors=matchup_survivors, collective_frontier=collective_frontier,
           selected=[[p["game_id"], p["player_id"]] for p in selected] if resolved else [],
           resolved=resolved,
           selection_policy="Promote complete current-season scoring situations: linked creation and scorer-owned finish, matching target-goalie concession, defensive exposure, and projected or confirmed role. No manual fill.")
    trace["G9"]["records"].extend(comparison_records)
    core = selected if resolved else []
    record(10, player_ids=[p["player_id"] for p in core], assembled=bool(core),
           exact_G9_decisions_preserved=True)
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
            "g9_entered_count": len(choices), "g8_to_g9_handoff": handoff,
            "matchup_survivors": matchup_survivors, "collective_frontier": collective_frontier,
            "evaluation_window": "whole_slate" if ledger.get("whole_slate") else "pregame",
            "pregame": bool(as_of and games and all(utc_instant(x.get("start_utc")) and as_of < utc_instant(x["start_utc"]) for x in games)),
            "games": [{"game_id": eid(g.get("game_id")), "start_utc": g.get("start_utc"),
                       "confirmed": mode == "confirmed" and g.get("confirmed") is True}
                      for g in games],
            "gate_trace": trace, "missing_evidence": missing, "blocking_errors": blocking_errors, "evaluated": contenders,
            "ledger_evidence_handoff": ledger_evidence_handoff,
            "selection_status": "assembled" if core else "unresolved",
            "certified": bool(core) and not blocking_errors, "certification_scope": "source-backed supplied snapshot; not independently collected", "engine": "unrestricted-g0-g10"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ledger")
    parser.add_argument("roster")
    parser.add_argument("date")
    args = parser.parse_args()
    with open(args.ledger, encoding="utf-8") as f:
        ledger = json.load(f)
    with open(args.roster, encoding="utf-8") as f:
        roster = json.load(f)
    print(json.dumps(run(ledger, roster, args.date), indent=2))


if __name__ == "__main__":
    main()
