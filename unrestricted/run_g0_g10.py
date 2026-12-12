"""Unrestricted G0–G10 runner for source-backed pregame evidence snapshots."""
import argparse
from collections import Counter, defaultdict
import json

try:
    from .unrestricted_blender import current_routes, goal_zone, route_value, utc_instant
except ImportError:  # direct CLI
    from unrestricted_blender import current_routes, goal_zone, route_value, utc_instant

try:
    from .permanent_gate_evidence import target_lane
    from .g2_archetype import evaluate_population
except ImportError:
    from permanent_gate_evidence import target_lane
    from g2_archetype import evaluate_population

GATES = ("Target selection", "Eligible population", "Shooter archetype", "Handedness",
         "Finishing mechanism", "Deployment", "Defensive interaction", "Puck creation",
         "Finishing ownership", "Collective resolution", "Core assembly")


def eid(value):
    return str(value) if value is not None else ""


def receipt(obj, as_of):
    stamp = utc_instant(obj.get("published_at"))
    return isinstance(obj.get("source"), str) and bool(obj["source"].strip()) and stamp and stamp <= as_of


def signature(goal):
    action = route_value(goal, "finishingAction")
    if not action:
        action = {
            "wrist": "wrist", "snap": "snap", "slap": "slap",
            "backhand": "backhand", "tip-in": "deflection",
            "deflected": "deflection",
        }.get(route_value(goal, "officialShotType"), "")
    return (action, route_value(goal, "goalieTarget"))


def valid_goals(ledger, as_of, date):
    """Credit and timestamps are validated independently of role projections."""
    valid = {}
    contradictory = set()
    for goal in ledger.get("historicalOfficialPbpEvents", []):
        key = (eid(goal.get("gameId")), eid(goal.get("eventId")))
        if (goal.get("type") != "goal" or goal.get("credited") is not True
                or not all(key) or not eid(goal.get("shooterId"))
                or not isinstance(goal.get("date"), str) or goal["date"] >= date
                or goal.get("emptyNet") or not receipt(goal, as_of)):
            continue
        if key in valid and valid[key] != goal:
            contradictory.add(key)
        valid[key] = goal
    return [g for key, g in valid.items() if key not in contradictory], sorted(contradictory)


def goalie_profiles_by_attack_side(game, goals):
    """Compare each opposing goalie's distinct credited finish/concession routes."""
    profiles = {}
    for side, other in (("home", "away"), ("away", "home")):
        goalie = eid(game.get(f"{other}_goalie"))
        observed = [e for e in goals if goalie and goalie == eid(e.get("goalieId"))
                    and all(signature(e))]
        profiles[side] = {signature(e) for e in observed}
    return profiles


def goal_id(goal):
    return (eid(goal.get("gameId")), eid(goal.get("eventId")))


def opponent_vulnerability_by_attack_side(game, goals):
    """G0 compares the two opposing goalies only; team defense is reserved for G6."""
    profiles = {}
    for side, other in (("home", "away"), ("away", "home")):
        goalie = eid(game.get(f"{other}_goalie"))
        goalie_goals = [e for e in goals if goalie and goalie == eid(e.get("goalieId"))]
        profiles[side] = {
            "target_goalie_id": goalie,
            "goalie_goals_conceded": len({goal_id(e) for e in goalie_goals}),
            "goalie_goal_event_ids": [list(goal_id(e)) for e in goalie_goals],
            "goalie_goal_routes": sorted({
                (signature(e)[0], signature(e)[1])
                for e in goalie_goals if all(signature(e))
            }),
            "goalie_goal_targets": sorted({
                signature(e)[1] for e in goalie_goals if signature(e)[1]
            }),
        }
    return profiles


def select_attack_side(profiles, goalie_vulnerability=None):
    """Choose the attacking side facing the weaker goalie.

    Actual credited goals conceded are the primary weakness signal. If totals
    tie, use the breadth of documented finishing-action/net-entry concessions
    and then distinct conceded target areas. G0 never compares team defense.
    """
    vulnerability = goalie_vulnerability or {}
    home_v = vulnerability.get("home", {})
    away_v = vulnerability.get("away", {})
    home_goals = home_v.get("goalie_goals_conceded")
    away_goals = away_v.get("goalie_goals_conceded")
    if home_goals is not None and away_goals is not None and home_goals != away_goals:
        return "home" if home_goals > away_goals else "away"

    home, away = profiles.get("home", set()), profiles.get("away", set())
    if len(home) != len(away):
        return "home" if len(home) > len(away) else "away"

    home_targets = len(home_v.get("goalie_goal_targets", []))
    away_targets = len(away_v.get("goalie_goal_targets", []))
    if home_targets != away_targets:
        return "home" if home_targets > away_targets else "away"

    home_routes = len(home_v.get("goalie_goal_routes", []))
    away_routes = len(away_v.get("goalie_goal_routes", []))
    if home_routes != away_routes:
        return "home" if home_routes > away_routes else "away"
    return None


def attack_side_selection_basis(profiles, goalie_vulnerability, selected_side):
    if selected_side is None:
        return "goalie concession evidence is tied; continue goalie-only weakness research"
    home_v = goalie_vulnerability.get("home", {})
    away_v = goalie_vulnerability.get("away", {})
    if home_v.get("goalie_goals_conceded") != away_v.get("goalie_goals_conceded"):
        return "target goalie has allowed more actual credited goals"
    home, away = profiles.get("home", set()), profiles.get("away", set())
    if len(home) != len(away):
        return "target goalie has conceded more distinct finishing-action/net-entry routes"
    if len(home_v.get("goalie_goal_targets", [])) != len(away_v.get("goalie_goal_targets", [])):
        return "target goalie has conceded goals across more distinct net-entry targets"
    return "target goalie has conceded more distinct finishing-action/net-entry routes"


def scorer_goal_zone_alignment(route):
    """Compare actual scorer-owned credited-goal zones with the target goalie's
    actual credited goals-against zones on this action/net-entry route.

    The route's creation origin is a separate G7 dimension and may be unknown;
    G9 zone comparison reads the goal events' own goalZone or PBP coordinates.
    """
    scorer_zones = sorted({
        zone for event in route.get("scorer_goals", [])
        if (zone := goal_zone(event))
    })
    goalie_zones = sorted({
        zone for event in route.get("goalie_goals", [])
        if (zone := goal_zone(event))
    })
    matched = sorted(set(scorer_zones) & set(goalie_zones))
    status = ("ALIGNED" if matched else
              "CONTRADICTED" if scorer_zones and goalie_zones else "UNKNOWN")
    return {
        "status": status,
        "scorer_goal_zones": scorer_zones,
        "target_goalie_conceded_goal_zones": goalie_zones,
        "matched_goal_zones": matched,
        "scorer_goal_event_ids": [list(goal_id(e)) for e in route.get("scorer_goals", [])
                                  if goal_zone(e)],
        "goalie_concession_event_ids": [list(goal_id(e)) for e in route.get("goalie_goals", [])
                                        if goal_zone(e)],
    }


def evidence_axes(route):
    """Positive corroboration on one route; no cross-route or volume scoring."""
    axes = {}
    own_goals = route["scorer_goals"]
    goalie_goals = route["goalie_goals"]
    defense_goals = route["defense_goals"]
    setup_ids = set(route["setup_player_ids"])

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
    if setup_ids:
        def credited_creators(e):
            source_roles = e.get("creatorIds", [])
            ids = (source_roles if isinstance(source_roles, list) else [])
            return {eid(x) for x in (*ids, e.get("assist1PlayerId"), e.get("assist2PlayerId"))}
        witness("current_creator_credited_on_same_finish", [
            e for e in route["creation_goals"] if credited_creators(e) & setup_ids])
    zone_alignment = scorer_goal_zone_alignment(route)
    for zone in zone_alignment["matched_goal_zones"]:
        axes[f"scorer_goal_zone_match:{zone}"] = True
    if route["facts"].get("shooting_orientation"):
        axes["same_handedness_as_target_goalie_concession"] = True
    return axes


def g9_goal_zone_profile(routes):
    """Summarize exact credited-goal-zone fit without using shot or goal volume.

    The comparison is lexicographic and unweighted:
      1) more distinct scorer/goalie goal zones in common,
      2) fewer scorer goal zones not conceded by that goalie on the route,
      3) more distinct aligned finishing-action/net-entry routes.
    """
    matched_zones = set()
    unmatched_scorer_zones = set()
    aligned_routes = set()
    route_evidence = []
    for route in routes:
        alignment = scorer_goal_zone_alignment(route)
        if alignment.get("status") != "ALIGNED":
            continue
        scorer_zones = set(alignment.get("scorer_goal_zones") or [])
        goalie_zones = set(alignment.get("target_goalie_conceded_goal_zones") or [])
        matched = set(alignment.get("matched_goal_zones") or [])
        if not matched:
            continue
        matched_zones.update(matched)
        unmatched_scorer_zones.update(scorer_zones - goalie_zones)
        aligned_routes.add((route.get("action"), route.get("target")))
        route_evidence.append({
            "action": route.get("action"),
            "net_entry_target": route.get("target"),
            "matched_goal_zones": sorted(matched),
            "scorer_goal_zones": sorted(scorer_zones),
            "target_goalie_conceded_goal_zones": sorted(goalie_zones),
            "scorer_goal_event_ids": [list(goal_id(e)) for e in route.get("scorer_goals", [])],
            "goalie_concession_event_ids": [list(goal_id(e)) for e in route.get("goalie_goals", [])],
        })
    score = (len(matched_zones), -len(unmatched_scorer_zones), len(aligned_routes))
    return {
        "aligned": bool(matched_zones),
        "matched_goal_zones": sorted(matched_zones),
        "unmatched_scorer_goal_zones": sorted(unmatched_scorer_zones),
        "aligned_action_net_entry_routes": [
            {"action": action, "target": target}
            for action, target in sorted(aligned_routes, key=lambda x: (x[0] or "", x[1] or ""))
        ],
        "matched_zone_count": len(matched_zones),
        "unmatched_scorer_zone_count": len(unmatched_scorer_zones),
        "aligned_route_count": len(aligned_routes),
        "selection_key": list(score),
        "route_evidence": route_evidence,
    }


def g9_select_core(profiles):
    """Select 3-4 candidates by the G9 zone-fit profile, retaining boundary ties."""
    ranked = sorted(
        ((key, profile) for key, profile in profiles.items() if profile.get("aligned")),
        key=lambda item: tuple(item[1].get("selection_key") or (0, 0, 0)),
        reverse=True,
    )
    if len(ranked) < 3:
        return [], ranked, [key for key, _ in ranked]
    if len(ranked) <= 4:
        return [key for key, _ in ranked], ranked, []
    scores = [tuple(profile.get("selection_key") or (0, 0, 0)) for _, profile in ranked]
    if scores[3] != scores[4]:
        return [key for key, _ in ranked[:4]], ranked, []
    if scores[2] != scores[3]:
        return [key for key, _ in ranked[:3]], ranked, []
    boundary_score = scores[2]
    boundary = [key for key, profile in ranked if tuple(profile.get("selection_key") or ()) == boundary_score]
    return [], ranked, boundary


def resolve_collectively(choices, established, record, *, whole_slate=False):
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

    if whole_slate:
        # Evaluate every G8 candidate, not only the old pairwise/local frontier.
        # Event IDs are witnesses, not comparable axes: one player's event IDs
        # cannot be expected to contain another player's. G9 compares the shared
        # scorer-goal/goalie-concession zones and distinct aligned finish routes.
        by_id = {key(player): player for player in choices}
        routes_by_id = defaultdict(list)
        for player, route, conclusion in established:
            routes_by_id[key(player)].append(route)

        zone_profiles = {}
        for pid in sorted(by_id):
            routes = routes_by_id.get(pid, [])
            profile = g9_goal_zone_profile(routes)
            zone_profiles[pid] = profile
            for route in routes:
                alignment = scorer_goal_zone_alignment(route)
                direct_alignment = bool(route.get("scorer_goals") and route.get("goalie_goals"))
                core_eligible = direct_alignment and alignment.get("status") == "ALIGNED"
                if alignment.get("status") == "CONTRADICTED":
                    reason = "scorer credited-goal zone differs from target-goalie credited goals-against zones"
                elif alignment.get("status") == "UNKNOWN":
                    reason = "scorer or target-goalie credited-goal zone is not documented"
                else:
                    reason = "scorer credited-goal zone matches target-goalie credited-goal zone"
                record(9, core_candidate=list(pid),
                       action=route.get("action"), target_goalie_weakness_target=route.get("target"),
                       direct_capability_vulnerability_alignment=direct_alignment,
                       scorer_action_capability=bool(route.get("scorer_goals")),
                       target_goalie_concession=bool(route.get("goalie_goals")),
                       scorer_goal_events=[list(goal_id(e)) for e in route.get("scorer_goals", [])],
                       goalie_concession_events=[list(goal_id(e)) for e in route.get("goalie_goals", [])],
                       goal_zone_alignment=alignment, core_eligible=core_eligible,
                       core_eligibility_reason=reason)
            record(9, g9_candidate_profile=list(pid), **profile)
            if profile["aligned"]:
                record(9, matchup_survivor=list(pid),
                       reason="candidate has at least one exact scorer-goal/target-goalie goal-zone alignment")

        selected_keys, ranked, unresolved_boundary = g9_select_core(zone_profiles)
        for rank, (pid, profile) in enumerate(ranked, 1):
            record(9, g9_candidate_rank=list(pid), rank=rank,
                   selection_key=profile["selection_key"],
                   matched_goal_zones=profile["matched_goal_zones"],
                   unmatched_scorer_goal_zones=profile["unmatched_scorer_goal_zones"],
                   aligned_action_net_entry_routes=profile["aligned_action_net_entry_routes"])
        if selected_keys:
            record(9, selected_frontier=[list(pid) for pid in selected_keys],
                   reason="lexicographic exact goal-zone fit; all tied candidates retained within the 3-4 player Core")
        else:
            record(9, unresolved_boundary=[list(pid) for pid in unresolved_boundary],
                   reason="fewer than three aligned candidates or the 3-4 player cutoff contains an unresolved tie")
        return [by_id[pid] for pid in selected_keys]

    def covers(a, b):
        # Compare independent corroboration across the entire attacking pool.
        # G4 route identity describes the mechanism, not eligibility for comparison.
        return bool(a and b) and all(
            any(challenger_axes <= winner_axes for _, winner_axes in a)
            for _, challenger_axes in b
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
    if whole_slate:
        # Core eligibility requires both independent action capability and
        # target-goalie concession evidence, plus a match between the scorer's
        # actual credited-goal zone and the target goalie's actual conceded-goal
        # zone. Puck-creation origin is a separate G7 field and is not a zone.
        supported = set()
        for pid in matchup_frontier_candidates:
            matched = False
            for player, route, _ in established:
                if key(player) != pid:
                    continue
                own = route["scorer_goals"]
                conceded = route["goalie_goals"]
                zone_alignment = scorer_goal_zone_alignment(route)
                direct_alignment = bool(own and conceded)
                core_eligible = direct_alignment and zone_alignment["status"] == "ALIGNED"
                if core_eligible:
                    matched = True
                if zone_alignment["status"] == "CONTRADICTED":
                    reason = "scorer credited-goal zone differs from target-goalie credited goals-against zones"
                elif zone_alignment["status"] == "UNKNOWN":
                    reason = "scorer or target-goalie credited-goal zone is not documented"
                else:
                    reason = "scorer credited-goal zone matches target-goalie credited goals-against zone"
                record(9, core_candidate=list(pid), direct_capability_vulnerability_alignment=direct_alignment,
                       scorer_action_capability=bool(own), target_goalie_concession=bool(conceded),
                       action=route["action"], target_goalie_weakness_target=route["target"],
                       scorer_goal_events=[list(goal_id(e)) for e in own],
                       goalie_concession_events=[list(goal_id(e)) for e in conceded],
                       goal_zone_alignment=zone_alignment, core_eligible=core_eligible,
                       core_eligibility_reason=reason)
            if matched:
                supported.add(pid)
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
    remaining = set(rivals)
    selected = []
    while remaining:
        frontier = sorted(pid for pid in remaining if not (rivals[pid] & remaining))
        if not frontier or len(selected) + len(frontier) > 4:
            record(9, unresolved_boundary=[list(pid) for pid in frontier],
                   already_selected=[list(pid) for pid in selected])
            return []
        winners = set(frontier)
        selected.extend(frontier)
        defeated = {pid for pid in remaining - winners if rivals[pid] & winners}
        record(9, selected_frontier=[list(pid) for pid in frontier],
               defeated_challengers=[list(pid) for pid in sorted(defeated)],
               reason="remove only candidates directly dominated by a selected, better-supported route")
        remaining.difference_update(winners | defeated)
    return [by_id[pid] for pid in selected] if 3 <= len(selected) <= 4 else []


def run(ledger, roster, date):
    trace = {f"G{i}": {"responsibility": name, "records": []}
             for i, name in enumerate(GATES)}
    missing = []
    blocking_errors = []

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
        ids = Counter(eid(g.get("game_id")) for g in games)
        roster_keys = Counter((eid(p.get("game_id")), eid(p.get("team")), eid(p.get("player_id")))
                              for p in roster)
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
            permanent = ledger.get("permanent_g0_g2") is True
            selected_lane = None
            if permanent:
                edge = {pid: profile for pid, profile in ledger.get("goalie_edge_profiles", {}).items()
                        if receipt(profile, as_of)}
                target, comparisons = target_lane(game, edge)
                selected_side = target["side"] if target else None
                selected_lane = target["lane"] if target else None
                record(0, game_id=gid, attacking_side=selected_side,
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
                       selection_basis="NHL EDGE zone-specific goalie comparison, with permanent player-ledger profile receipts")
            else:
                profiles = goalie_profiles_by_attack_side(game, goal_events)
                opponent_vulnerability = opponent_vulnerability_by_attack_side(game, goal_events)
                for side, vulnerability in opponent_vulnerability.items():
                    profile = master.get("goalies", {}).get(vulnerability["target_goalie_id"])
                    if profile:
                        vulnerability["master_profile_receipt"] = {
                            "source": master.get("source"), "observed_at": master.get("observed_at"),
                            "scope": master.get("scope"), "profile": profile,
                        }
                selected_side = select_attack_side(profiles, opponent_vulnerability)
                selection_basis = attack_side_selection_basis(
                    profiles, opponent_vulnerability, selected_side
                )
                record(0, game_id=gid,
                       attacking_sides=[selected_side] if selected_side else [],
                       attacking_side=selected_side,
                       target_goalie=game.get("away_goalie" if selected_side == "home" else "home_goalie")
                           if selected_side else None,
                       selection_basis=selection_basis,
                       route_tie_is_terminal=False,
                       opponent_vulnerability=opponent_vulnerability,
                       no_team_defense_comparison_at_G0=True,
                       source=game["source"],
                       goalie_profiles={side: sorted(profile) for side, profile in profiles.items()})
                if selected_side is None:
                    issue(0, "additional source-backed goalie-only weakness comparison required after credited-goal and concession-route review",
                          game_id=gid)
            if permanent and selected_side is None:
                issue(0, "EDGE lane comparison requires further sourced goalie evidence", game_id=gid)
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
                record(1, game_id=gid, team=team, eligible_player_ids=sorted(observed), complete=complete,
                       permanent_ledger_profile_count=len(ledger_profiled_ids),
                       permanent_ledger_profiled_player_ids=ledger_profiled_ids)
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
                event_by_id = {goal_id(e): e for e in goal_events}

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
                g2_profiles = evaluate_population(
                    eligible, goal_events, selected_lane,
                    ledger.get("skater_edge_profiles", {}),
                    ledger.get("g2_research_coverage", {}).get("players", {}),
                    permanent_skater_profiles,
                    ledger.get("scouting_ledger", {}).get("skaters", {}),
                ) if permanent else {}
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
                    archetype = {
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
                    if permanent:
                        profile = g2_profiles[pid]
                        archetype.update(profile)
                        # G2 uses the player's own NHL EDGE credited-goal
                        # origins against G0's selected goalie weakness lane.
                        # Event actions remain available to G4; recap labels
                        # are corroboration, never a mandatory G2 input.
                        own_actions = sorted({signature(e)[0] for e in own if signature(e)[0]})
                        g2_pass = profile["decision"] == "PASS"
                        g2_decision = ("PASS" if g2_pass else
                                       "ELIMINATED" if profile["decision"] == "ELIMINATED" else "PENDING")
                    else:
                        g2_pass = bool(contextual)
                        g2_decision = "PASS" if g2_pass else "PENDING"
                    record(2, **identity, decision=g2_decision,
                           advanced=g2_pass, shooter_archetype=archetype,
                           independent_of_target_goalie=True)
                    if g2_pass:
                        g2_candidates.append((p, own, own_actions))
                    elif g2_decision == "PENDING":
                        issue(2, "NHL EDGE skater goal-origin lane evidence must be collected",
                              player_id=pid, game_id=gid, blocking=False)
                for p, own, own_actions in g2_candidates:
                    pid = p["player_id"]
                    identity = dict(game_id=gid, player_id=pid)

                    if not permanent_profiles:
                        # Backward-compatible path for older offline unit fixtures
                        # that do not include the permanent player-profile ledger.
                        hand_source = p.get("shoots_source") or p.get("source")
                        hand_published_at = p.get("shoots_published_at") or p.get("published_at")
                        raw_hand = str(route_value(p, "shoots") or "").strip().lower()
                        handedness = {"l": "left", "r": "right"}.get(raw_hand, raw_hand)
                        hand_receipt = receipt(
                            {"source": hand_source, "published_at": hand_published_at}, as_of
                        )
                        if not hand_receipt or handedness not in {"left", "right"}:
                            record(3, **identity, decision="PENDING", advanced=False,
                                   reason="candidate shooting-hand receipt missing")
                            issue(3, "candidate shooting-hand source must be collected", player_id=pid, game_id=gid)
                            continue
                        concession_hands = [(e, sourced_goal_hand(e)) for e in conceded]
                        concession_hand_counts = Counter(h for _, h in concession_hands if h)
                        conceded_handedness = sorted(concession_hand_counts)
                        hand_matches = [e for e, hand in concession_hands if hand == handedness]
                        handedness_supported = bool(hand_matches)
                        incomplete_hand_sample = not conceded or any(h is None for _, h in concession_hands)
                        hand_decision = ("PASS" if handedness_supported else
                                         "PENDING" if incomplete_hand_sample else "ELIMINATED")
                        record(3, **identity, decision=hand_decision,
                               advanced=handedness_supported, shoots=handedness,
                               source=hand_source, published_at=hand_published_at,
                               player_goal_handedness=sorted({h for e in own if (h := sourced_goal_hand(e))}),
                               opposing_goalie_concession_handedness=conceded_handedness,
                               target_goalie_credited_goals_by_hand=dict(concession_hand_counts),
                               matching_concession_event_ids=[list(goal_id(e)) for e in hand_matches],
                               handedness_decision_basis="legacy hand-only receipt; permanent ledger not supplied",
                               hand_matches_target_goalie_concession=handedness_supported)
                        if hand_decision == "PENDING":
                            issue(3, "target-goalie credited-goal handedness sample must be collected",
                                  player_id=pid, game_id=gid, goalie_id=goalie)
                        if not handedness_supported:
                            continue
                    else:
                        # G3 — use the permanent ledger's exact shooter hand + F/D
                        # concession buckets for the G0 target goalie. A hand-only match
                        # is not sufficient to pass this gate.
                        permanent_skater = permanent_skater_profiles.get(pid, {})
                        if not selected_lane:
                        # Backward-compatible legacy path for offline fixtures and
                        # historical snapshots that predate exact NHL EDGE lane receipts.
                        legacy_routes = sorted({signature(e) for e in hand_matches if all(signature(e))})
                        g4_events_by_key = defaultdict(list)
                        for action, target in legacy_routes:
                            g4_events_by_key[(action, target)].extend(
                                e for e in hand_matches if signature(e) == (action, target)
                            )
                        aligned_mechanisms = [
                            {"action": action, "target": target, "status": "DIRECT",
                             "flags": [], "shot_origin_lane": None,
                             "scorer_net_entry_targets": sorted(own_targets_by_action.get(action, set())),
                             "goalie_goal_ids": [list(goal_id(e)) for e in g4_events_by_key[(action, target)]],
                             "scorer_goal_ids": [list(goal_id(e)) for e in own if signature(e)[0] == action]}
                            for action, target in legacy_routes if action in own_actions
                        ]
                        if not legacy_routes:
                            record(4, **identity, decision="PENDING", advanced=False,
                                   reason="legacy snapshot has no action/net-entry goalie concessions")
                            issue(4, "legacy action/net-entry evidence unavailable",
                                  blocking=False, player_id=pid, game_id=gid, goalie_id=goalie)
                            continue
                        if not aligned_mechanisms:
                            record(4, **identity, decision="ELIMINATED", advanced=False,
                                   player_actions=own_actions, target_goalie_concessions=[
                                       {"action": action, "target": target} for action, target in legacy_routes
                                   ], reason="legacy target-goalie action/net-entry route does not match scorer capability")
                            continue
                        record(4, **identity, decision="PASS", advanced=True,
                               player_actions=own_actions,
                               target_goalie_concessions=[
                                   {"action": action, "target": target} for action, target in legacy_routes
                               ],
                               aligned_mechanisms=aligned_mechanisms,
                               no_head_to_head_requirement=True,
                               evidence_source="legacy sourced goalie concession event set")
                    else:
                        permanent_goalie = permanent_goalie_profiles.get(goalie, {})
                            hand_source = p.get("shoots_source") or p.get("source")
                            hand_published_at = p.get("shoots_published_at") or p.get("published_at")
                            raw_hand = str(route_value(p, "shoots") or permanent_skater.get("shooting_hand") or "").strip().upper()
                            handedness = {"L": "left", "R": "right"}.get(raw_hand, "")
                            ledger_hand_evidence = permanent_skater.get("handedness_evidence", [])
                            hand_receipt = receipt(
                                {"source": hand_source, "published_at": hand_published_at}, as_of
                            ) or (handedness in {"left", "right"} and bool(ledger_hand_evidence))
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
                                if not event_code:
                                    event_position = (
                                        event.get("shooterPosition") or event.get("shooter_position")
                                        or event.get("position")
                                    )
                                    event_code = event_position_code({"position": event_position})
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
                                            not matching_ledger_ids or goal_id(event) in matching_ledger_ids
                                        )
                                    ]
                                if not hand_matches:
                                    hand_matches = [event for event, event_hand in concession_hands if event_hand == handedness]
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
                                   source=hand_source or (ledger_hand_evidence[0].get("source") if ledger_hand_evidence else None),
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

                        # G4 — use the saved goalie concession ledger, not only the
                        # narrow G3 hand-match event subset. G3 already owns hand/F-D
                        # compatibility; G4 independently checks exact G0 lane,
                        # finishing action, and net-entry target. Unknown net entry is
                        # carried with an explicit flag, never guessed.
                        permanent_goalie = permanent_goalie_profiles.get(goalie, {})
                        permanent_skater = permanent_skater_profiles.get(pid, {})
                        scouting_skater = ledger.get("scouting_ledger", {}).get("skaters", {}).get(pid, {})
                        scouting_goalie = ledger.get("scouting_ledger", {}).get("goalies", {}).get(goalie, {})
                        own_actions = set(own_actions)
                        for action_map in (
                            permanent_skater.get("observed_finishing_actions") or {},
                            scouting_skater.get("finishing_actions") or {},
                        ):
                            own_actions.update(str(action) for action, count in action_map.items() if action and count)
                        own_actions = sorted(own_actions)
                        own_targets_by_action = defaultdict(set)
                        for event in own:
                            action, target = signature(event)
                            if action and target:
                                own_targets_by_action[action].add(target)

                        goalie_event_map = {goal_id(e): dict(e) for e in conceded if all(goal_id(e))}
                        for event in scouting_goalie.get("concessions", []):
                            key = goal_id(event)
                            if not all(key) or not event.get("source") or not event.get("published_at"):
                                continue
                            merged = goalie_event_map.setdefault(key, {})
                            for field, value in event.items():
                                if merged.get(field) in (None, "", [], {}) and value not in (None, "", [], {}):
                                    merged[field] = value
                            merged.setdefault("goalieId", goalie)
                        for event in permanent_goalie.get("hand_position_concession_events", []):
                            if not str(event.get("evidence_status") or "").lower().startswith("verified"):
                                continue
                            lane_value = event.get("target_lane")
                            lane_source = event.get("target_profile_source") or event.get("source")
                            lane_stamp = event.get("target_profile_published_at") or event.get("published_at") or event.get("as_of")
                            if not lane_value or not lane_source or not receipt(
                                {"source": lane_source, "published_at": lane_stamp}, as_of
                            ):
                                continue
                            key = goal_id(event)
                            if not all(key):
                                continue
                            merged = goalie_event_map.setdefault(key, {
                                "gameId": key[0], "eventId": key[1], "goalieId": goalie,
                                "shooterId": event.get("shooter_id") or event.get("shooterId"),
                                "date": event.get("date"), "source": lane_source,
                                "published_at": lane_stamp,
                            })
                            merged.setdefault("edgeArea", lane_value)
                            merged.setdefault("edgeAreaSource", lane_source)
                            merged.setdefault("finishingAction", event.get("finishing_action"))
                            merged.setdefault("officialShotType", event.get("shot_type"))
                            if event.get("goalieTarget") or event.get("goalie_target"):
                                merged.setdefault("goalieTarget", event.get("goalieTarget") or event.get("goalie_target"))

                        def exact_g0_lane(event):
                            lane_value = event.get("edgeArea")
                            lane_source = event.get("edgeAreaSource")
                            lane_stamp = event.get("edgeAreaPublishedAt") or event.get("published_at")
                            if not lane_value:
                                lane_value = event.get("target_lane")
                                lane_source = event.get("target_profile_source") or event.get("source")
                                lane_stamp = event.get("target_profile_published_at") or event.get("published_at") or event.get("as_of")
                            if not lane_value or not lane_source or not receipt(
                                {"source": lane_source, "published_at": lane_stamp}, as_of
                            ):
                                return None
                            return route_value({"edgeArea": lane_value}, "edgeArea")

                        g4_goalie_events = []
                        exact_lane_events = []
                        approximate_lane_events = []
                        for event in goalie_event_map.values():
                            lane = exact_g0_lane(event)
                            if lane == selected_lane:
                                exact_lane_events.append(event)
                                action, target = signature(event)
                                if action:
                                    g4_goalie_events.append((action, target or None, event))
                            elif route_value(event, "providerOriginZone") == selected_lane:
                                approximate_lane_events.append(event)

                        g4_events_by_key = defaultdict(list)
                        for action, target, event in g4_goalie_events:
                            g4_events_by_key[(action, target)].append(event)
                        goalie_routes = sorted(g4_events_by_key, key=lambda x: (x[0], x[1] or ""))
                        aligned_mechanisms = []
                        for action, target in goalie_routes:
                            if action not in own_actions:
                                continue
                            scorer_targets = sorted(own_targets_by_action.get(action, set()))
                            if target and scorer_targets and target not in scorer_targets:
                                continue
                            if target and target in scorer_targets:
                                status = "DIRECT"
                                flags = []
                            elif target:
                                status = "FLAGGED_SCORER_NET_ENTRY_UNKNOWN"
                                flags = ["SCORER_NET_ENTRY_UNKNOWN"]
                            else:
                                status = "FLAGGED_NET_ENTRY_UNKNOWN"
                                flags = ["GOALIE_NET_ENTRY_UNKNOWN"]
                            aligned_mechanisms.append({
                                "action": action, "target": target, "status": status,
                                "flags": flags, "shot_origin_lane": selected_lane,
                                "scorer_net_entry_targets": scorer_targets,
                                "goalie_goal_ids": [list(goal_id(e)) for e in g4_events_by_key[(action, target)]],
                                "scorer_goal_ids": [list(goal_id(e)) for e in own if signature(e)[0] == action],
                            })
                        if not exact_lane_events:
                            record(4, **identity, decision="PENDING", advanced=False,
                                   player_actions=own_actions, selected_goalie_lane=selected_lane,
                                   exact_lane_concession_event_count=0,
                                   approximate_lane_concession_event_count=len(approximate_lane_events),
                                   reason="saved goalie concession ledger has no source-verified event in the G0-selected lane")
                            issue(4, "exact G0-lane finishing-mechanism evidence is not present in the saved goalie ledger",
                                  blocking=False, player_id=pid, game_id=gid, goalie_id=goalie)
                            continue
                        if not aligned_mechanisms:
                            action_events = [e for e in exact_lane_events if signature(e)[0]]
                            decision = "ELIMINATED" if action_events and own_actions else "PENDING"
                            record(4, **identity, decision=decision, advanced=False,
                                   player_actions=own_actions, selected_goalie_lane=selected_lane,
                                   target_goalie_lane_actions=sorted({signature(e)[0] for e in action_events}),
                                   exact_lane_concession_event_count=len(exact_lane_events),
                                   reason=("verified G0-lane finishing actions do not match the player's documented action capability"
                                           if decision == "ELIMINATED" else "G0-lane event action evidence is incomplete"))
                            if decision == "PENDING":
                                issue(4, "G0-lane finishing-action evidence remains incomplete",
                                      blocking=False, player_id=pid, game_id=gid, goalie_id=goalie)
                            continue
                        g4_pass = True
                        record(4, **identity, decision="PASS", advanced=True,
                               player_actions=own_actions, selected_goalie_lane=selected_lane,
                               exact_lane_concession_event_count=len(exact_lane_events),
                               approximate_lane_concession_event_count=len(approximate_lane_events),
                               target_goalie_concessions=[
                                   {"action": action, "target": target}
                                   for action, target in goalie_routes
                               ],
                               aligned_mechanisms=aligned_mechanisms,
                               g4_flags=sorted({flag for item in aligned_mechanisms for flag in item["flags"]}),
                               no_head_to_head_requirement=True,
                               evidence_source="saved scouting-ledger goalie concessions + verified permanent goalie event receipts")

                    aligned_keys = {(x["action"], x["target"]) for x in aligned_mechanisms}
                    g4_status_by_key = {
                        (x["action"], x["target"]): (x["status"], x["flags"])
                        for x in aligned_mechanisms
                    }

                    def attach_g4_evidence(route, play, action, target):
                        status, flags = g4_status_by_key[(action, target)]
                        return dict(
                            route, play=play, g4_status=status, g4_flags=list(flags),
                            g4_goalie_events=list(g4_events_by_key.get((action, target), [])),
                        )

                    # G5 — today's RotoWire deployment must put the candidate into
                    # a unit carrying one of the aligned scoring situations. G4
                    # net-entry uncertainty is carried forward explicitly.
                    player_routes = projections[(gid, team, pid)]
                    access_routes = []
                    for route in player_routes:
                        play = route["play"]
                        action = route_value(play, "action")
                        target = route_value(play, "goalie_target") or None
                        if not play.get("unit"):
                            continue
                        if play.get("role_projection_method") == (
                            "HISTORICAL_CREDITED_GOAL_CHAIN_JOINED_TO_DATED_PROJECTED_LINE_UNIT"
                        ):
                            # The old goal proves the action and role, not where
                            # tonight's goalie is beaten. Carry G4's independently
                            # evidenced target into the current deployment route.
                            for aligned_action, aligned_target in sorted(
                                aligned_keys, key=lambda x: (x[0], x[1] or "")
                            ):
                                if aligned_action == action:
                                    access_routes.append(attach_g4_evidence(
                                        route,
                                        dict(play, historical_net_entry_target=target,
                                             goalie_target=aligned_target),
                                        action, aligned_target,
                                    ))
                        elif (action, target) in aligned_keys:
                            access_routes.append(attach_g4_evidence(route, play, action, target))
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
                               "g4_status": route.get("g4_status"),
                               "g4_flags": route.get("g4_flags", []),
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

                    # G7 — trace the exact setup-to-finisher event. A credited
                    # assist is evidence of creation, not a current-teammate requirement;
                    # self-created/rebound routes require their own event receipt.
                    creation_routes = []
                    for route, defense_fit in defense_routes:
                        play = route["play"]
                        setup_ids = {eid(x) for x in route.get("setup_player_ids", [])}
                        goal_ref = play.get("historical_goal_reference") or {}
                        goal_ref_key = (eid(goal_ref.get("gameId")), eid(goal_ref.get("eventId")))
                        goal_event = event_by_id.get(goal_ref_key)
                        assists = {
                            eid(goal_event.get("assist1PlayerId")),
                            eid(goal_event.get("assist2PlayerId")),
                        } if goal_event else set()
                        candidate_role = route.get("candidate_role")
                        creation = route_value(play, "creation")
                        origin = route_value(play, "opportunity_origin")
                        if candidate_role == "setup":
                            creation_fit = ([goal_event] if goal_event and pid in setup_ids and pid in assists else [])
                        else:
                            # Creation belongs to the aligned scoring route, not
                            # to whether a particular historical assister is on
                            # today's unit. G5 already owns current deployment.
                            creation_fit = [
                                e for e in own
                                if (not all(goal_ref_key) or goal_id(e) == goal_ref_key)
                                and (
                                    (creation and route_value(e, "delivery") == creation)
                                    or (origin and route_value(e, "opportunityOrigin") == origin
                                        and creation in {"self_created", "self_recovery", "own_rebound"})
                                    or e.get("selfCreated") is True
                                )
                            ]
                            if (goal_event and eid(goal_event.get("shooterId")) == pid
                                    and (setup_ids or play.get("setup_role"))
                                    and any(assists) and goal_event not in creation_fit):
                                creation_fit.append(goal_event)
                        if creation_fit:
                            creation_routes.append((route, defense_fit, creation_fit))
                    g7_pass = bool(creation_routes)
                    record(7, **identity, decision="PASS" if g7_pass else "ELIMINATED",
                           advanced=g7_pass, entering_routes=len(defense_routes),
                           advancing_routes=len(creation_routes),
                           creation=[{
                               "candidate_role": route.get("candidate_role"),
                               "creation": route_value(route["play"], "creation"),
                               "setup_status": route.get("setup_status"),
                               "setup_player_ids": route.get("setup_player_ids", []),
                               "goal_event_ids": [list(goal_id(e)) for e in creation_fit],
                           } for route, _, creation_fit in creation_routes])
                    if not g7_pass:
                        continue

                    # G8 — credited finisher ownership. Setup/assist-only candidates
                    # can pass G7's creation chain but are eliminated here.
                    finishing_routes = []
                    g8_rows = []
                    for route, defense_fit, creation_fit in creation_routes:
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
                            "decision": "PASS" if is_finisher else "ELIMINATED",
                        })
                        if is_finisher:
                            play_action = route_value(play, "action")
                            play_target = route_value(play, "goalie_target")
                            own_fit = [e for e in own if signature(e)[0] == play_action]
                            goalie_fit = list(route.get("g4_goalie_events") or [
                                e for e in hand_matches if signature(e) == (play_action, play_target)
                            ])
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
                                g4_status=route.get("g4_status"),
                                g4_flags=route.get("g4_flags", []),
                                creation=route_value(play, "creation"), origin=origin,
                                breakdown=breakdown,
                                opponent_breakdowns=sorted({
                                    route_value(e, "defensiveBreakdown") for e in defense_fit
                                }),
                                facts=facts, status=route.get("status"),
                                unit=play.get("unit"), source=play.get("source"),
                                setup_status=route.get("setup_status"),
                                setup_player_ids=route.get("setup_player_ids", []),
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
    # G10 assembles G9 exactly without a time or coverage veto.
    full_slate = bool(expected_games) and set(expected_games) == complete_game_ids
    full_slate = full_slate and not any(x['gate'] in ('G0', 'G1') for x in blocking_errors)
    selected = (resolve_collectively(choices, candidate_routes, compare_record, whole_slate=ledger.get('whole_slate') is True)
                if choices else [])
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
    record(9, evaluated=[[p["game_id"], p["player_id"]] for p in contenders],
           complete_pool_games=sorted(complete_game_ids), full_slate_coverage=full_slate,
           candidate_profiles=collective_profiles,
           supported=[[p["game_id"], p["player_id"]] for p in choices],
           matchup_survivors=matchup_survivors, collective_frontier=collective_frontier,
           selected=[[p["game_id"], p["player_id"]] for p in selected] if resolved else [],
           resolved=resolved,
           selection_policy=("all G8 candidates; lexicographic exact credited-goal-zone overlap breadth, fewer unmatched scorer zones, then distinct aligned action/net-entry routes; no weights, shot-volume, goal-count, date, odds, or arbitrary tie-breaks; retain ties within four" if ledger.get("whole_slate") else "collective cumulative conclusions; unknown dimensions remain unknown; shared finishing roles retained; no weights, arbitrary rank cutoff, or game quota"))
    trace["G9"]["records"].extend(comparison_records)
    core = selected if resolved else []
    record(10, player_ids=[p["player_id"] for p in core], assembled=bool(core),
           exact_G9_decisions_preserved=True)
    gate_progression = {
        f"G{i}": {
            "entered": len(trace[f"G{i}"]["records"]),
            "passed": sum(row.get("advanced") is True for row in trace[f"G{i}"]["records"]),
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
