"""Unrestricted G0–G10 runner for source-backed pregame evidence snapshots."""
import argparse
from collections import Counter, defaultdict
import json

try:
    from . import alignment_g0_g6 as ag
    from .unrestricted_blender import current_routes, route_value, utc_instant
except ImportError:  # direct CLI
    import alignment_g0_g6 as ag
    from unrestricted_blender import current_routes, route_value, utc_instant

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
    if route["facts"].get("shooting_orientation"):
        axes["same_handedness_as_target_goalie_concession"] = True
    return axes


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
               corroboration=axes)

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
        # Only compare matchup frontier members with both sides of the
        # action-to-vulnerability match documented. Calendar dates establish
        # pregame provenance, not relative scoring alignment.
        supported = set()
        for pid in matchup_frontier_candidates:
            matched = False
            for player, route, _ in established:
                if key(player) != pid or not route["scorer_goals"] or not route["goalie_goals"]:
                    continue
                matched = True
                record(9, core_candidate=list(pid), direct_capability_vulnerability_alignment=True,
                       scorer_action_capability=True, target_goalie_concession=True,
                       action=route["action"], target_goalie_weakness_target=route["target"],
                       scorer_goal_events=[list(goal_id(e)) for e in route["scorer_goals"]],
                       goalie_concession_events=[list(goal_id(e)) for e in route["goalie_goals"]])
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
    games = ledger.get("games", [])
    mode = ledger.get("mode")
    aligned_walkthrough = ledger.get("g0_g6_alignment") == ag.VERSION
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
            profiles = goalie_profiles_by_attack_side(game, goal_events)
            opponent_vulnerability = opponent_vulnerability_by_attack_side(game, goal_events)
            chosen_zone = None
            edge = {}
            if aligned_walkthrough:
                goalie_rows = ledger.get("edge_goalie_zones", {})
                for side, other in (("home", "away"), ("away", "home")):
                    goalie_id = eid(game[f"{other}_goalie"])
                    data = goalie_rows.get(goalie_id, {})
                    if receipt(data, as_of) and utc_instant(data["published_at"]) < cutoff:
                        edge[side] = data
                selected_side, chosen_zone = ag.select_edge_zone(edge)
                selection_basis = "NHL EDGE save percentages by shot-origin zone and tracked samples"
            else:
                selected_side = select_attack_side(profiles, opponent_vulnerability)
                selection_basis = attack_side_selection_basis(
                    profiles, opponent_vulnerability, selected_side
                )
            record(0, game_id=gid,
                   attacking_sides=[selected_side] if selected_side else [],
                   attacking_side=selected_side,
                   target_goalie=game.get("away_goalie" if selected_side == "home" else "home_goalie")
                       if selected_side else None,
                   selection_basis=selection_basis, selected_shot_origin_zone=chosen_zone,
                   goalie_zone_receipts=edge,
                   route_tie_is_terminal=False,
                   opponent_vulnerability=opponent_vulnerability,
                   no_team_defense_comparison_at_G0=True,
                   source=game["source"],
                   goalie_profiles={side: sorted(profile) for side, profile in profiles.items()})
            if selected_side is None:
                issue(0, ("dated NHL EDGE goalie-zone receipts or separation still needed"
                          if aligned_walkthrough else
                          "additional source-backed goalie-only weakness comparison required after credited-goal and concession-route review"),
                      game_id=gid)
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
                                   and (not aligned_walkthrough or ag.group(p.get("position")) is not None)
                                   and (mode != "confirmed" or p.get("confirmed") is True)
                                   and receipt(p, as_of) and eid(p.get("goalie")) == goalie
                                   and roster_keys[(gid, team, eid(p["player_id"]))] == 1]
                observed = {eid(p["player_id"]) for p in verified_roster}
                complete = bool(expected) and len(set(expected)) == len(expected) and (
                    set(expected) == observed == roster_ids)
                record(1, game_id=gid, team=team, eligible_player_ids=sorted(observed),
                       eligible_players=[{"id": eid(p["player_id"]), "name": p["player"],
                                          "position": p.get("position")} for p in verified_roster],
                       complete=complete)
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
                conceded = [e for e in goal_events if eid(e.get("goalieId")) == goalie
                            and (not aligned_walkthrough or ag.zone(e) == chosen_zone)]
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

                for p in eligible:
                    pid = p["player_id"]
                    identity = dict(game_id=gid, player_id=pid)
                    pos = ag.group(p.get("position"))
                    own = [e for e in goal_events if eid(e.get("shooterId")) == pid]

                    # G2 — the player's own shooter archetype. This is independent
                    # of tonight's goalie; opponent matching belongs to G4.
                    tagged, in_lane = (ag.player_archetype_events(own, chosen_zone)
                                       if aligned_walkthrough else ([], []))
                    own_actions = (sorted({ag.route_action(e) for e in in_lane if ag.route_action(e)})
                                   if aligned_walkthrough else
                                   sorted({signature(e)[0] for e in own if signature(e)[0]}))
                    archetype = {
                        "credited_goal_ids": [list(goal_id(e)) for e in own],
                        "finishing_actions": own_actions,
                        "net_entry_targets": sorted({signature(e)[1] for e in own if signature(e)[1]}),
                        "creation_deliveries": sorted({route_value(e, "delivery") for e in own
                                                       if route_value(e, "delivery")}),
                        "goal_zones": sorted({route_value(e, "goalZone") for e in own
                                              if route_value(e, "goalZone")}),
                        "status": "documented" if own_actions else "no_documented_shooter_archetype",
                    }
                    g2_pass = bool(in_lane) if aligned_walkthrough else bool(own_actions)
                    g2_decision = "PASS" if g2_pass else "ELIMINATED"
                    if aligned_walkthrough:
                        g2_decision = ("PASS" if g2_pass else
                                       "ELIMINATED" if tagged and all(ag.zone(e) for e in tagged)
                                       else "PENDING")
                        archetype.update(status="documented" if tagged else "no_documented_shooter_archetype",
                                         labels=sorted({ag.norm(e["shooterArchetype"]) for e in tagged}),
                                         tagged_goal_ids=[list(goal_id(e)) for e in tagged],
                                         qualifying_lane_goal_ids=[list(goal_id(e)) for e in in_lane],
                                         target_shot_origin_zone=chosen_zone)
                    record(2, **identity, decision=g2_decision,
                           advanced=g2_pass, shooter_archetype=archetype,
                           independent_of_target_goalie=True)
                    if not g2_pass:
                        continue

                    # G3 — handedness is compared with shooters who actually scored
                    # on the G0 target goalie. The candidate is never compared with
                    # their own handedness receipt.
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
                    hand_matches = [e for e, hand in concession_hands if hand == handedness
                                    and (not aligned_walkthrough or ag.group(e.get("shooterPosition")) == pos)]
                    handedness_supported = bool(hand_matches)
                    hand_profiles, unclassified = (ag.profile_counts(conceded, sourced_goal_hand)
                                                   if aligned_walkthrough else ({}, []))
                    official_zone_goals = (edge.get(selected, {}).get("zones", {}).get(chosen_zone, {})
                                           .get("goals")) if aligned_walkthrough else None
                    incomplete_hand_sample = (not conceded or any(h is None for _, h in concession_hands)
                                              or bool(unclassified)
                                              or (official_zone_goals is not None
                                                  and len({goal_id(e) for e in conceded}) < official_zone_goals))
                    hand_decision = ("PASS" if handedness_supported else
                                     "PENDING" if incomplete_hand_sample else "ELIMINATED")
                    record(3, **identity, decision=hand_decision,
                           advanced=handedness_supported, shoots=handedness,
                           source=hand_source, published_at=hand_published_at,
                           player_goal_handedness=sorted({h for e in own if (h := sourced_goal_hand(e))}),
                           opposing_goalie_concession_handedness=conceded_handedness,
                           target_goalie_credited_goals_by_hand=dict(concession_hand_counts),
                           target_goalie_credited_goals_by_hand_and_position=hand_profiles,
                           shooter_position_group=pos, unclassified_event_ids=unclassified,
                           boundary_event_ids=[list(goal_id(e)) for e in conceded if e.get("zoneBoundary")],
                           edge_credited_goals_in_selected_zone=official_zone_goals,
                           matching_concession_event_ids=[list(goal_id(e)) for e in hand_matches],
                           handedness_decision_basis="independent goalie concession from the shooter's hand; no count veto",
                           hand_matches_target_goalie_concession=handedness_supported)
                    if hand_decision == "PENDING":
                        issue(3, "target-goalie credited-goal handedness sample must be collected",
                              player_id=pid, game_id=gid, goalie_id=goalie)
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
                    g4_flags = []
                    if aligned_walkthrough:
                        clean = [e for e in hand_matches if not e.get("zoneBoundary")
                                 and not e.get("conditionalGoalieState")]
                        qualified = [(ag.route_action(e), ag.target(e)) for e in clean]
                        goalie_routes = sorted({(a, t) for a, t in qualified if a and t})
                        aligned_mechanisms = []
                        for action, target in goalie_routes:
                            exact_scorer = [e for e in in_lane if ag.route_action(e) == action
                                            and ag.target(e) == target]
                            # NJ walkthrough basis: known same action and lane may
                            # advance with missing shooter net-entry evidence. A
                            # known conflicting shooter target is not this case.
                            unknown_target_scorer = [e for e in in_lane if ag.route_action(e) == action
                                                     and not ag.target(e)]
                            if exact_scorer or unknown_target_scorer:
                                aligned_mechanisms.append({
                                    "action":action, "target":target, "alignment":("exact_action_and_target" if exact_scorer else "action_and_lane_match_net_entry_unverified"),
                                    "scorer_net_entry_verified":bool(exact_scorer),
                                    "unverified_scorer_event_ids":[list(goal_id(e)) for e in unknown_target_scorer],
                                    "goalie_goal_ids":[list(goal_id(e)) for e in clean
                                                       if (ag.route_action(e), ag.target(e)) == (action, target)],
                                    "scorer_goal_ids":[list(goal_id(e)) for e in (exact_scorer or unknown_target_scorer)],
                                })
                        for e in in_lane:
                            action = ag.route_action(e)
                            similar = [x for x in hand_matches if action and ag.route_action(x) == action]
                            if similar and not any(m["action"] == action for m in aligned_mechanisms):
                                flag = {"action":action, "scorer_goal_id":list(goal_id(e)),
                                        "candidate_target":ag.target(e) or None,
                                        "clean_goalie_event_ids":[list(goal_id(x)) for x in similar if x in clean],
                                        "conditional_goalie_event_ids":[list(goal_id(x)) for x in similar if x not in clean]}
                                if flag not in g4_flags:
                                    g4_flags.append(flag)
                        boundary_own = [e for e in tagged if ag.zone(e) == chosen_zone and e.get("zoneBoundary")
                                        and any(ag.route_action(x) == ag.route_action(e)
                                                for x in hand_matches if ag.route_action(x))]
                        if not aligned_mechanisms and not g4_flags and (not goalie_routes or boundary_own):
                            record(4, **identity, decision="PENDING", advanced=False, player_actions=own_actions,
                                   target_goalie_concessions=goalie_routes,
                                   disputed_own_event_ids=[list(goal_id(e)) for e in boundary_own],
                                   reason="document the selected lane's finishing actions and net-entry evidence")
                            issue(4, "direct goalie action and net-entry match not yet documented", blocking=False,
                                  player_id=pid, game_id=gid)
                            continue
                    if not goalie_routes and not aligned_walkthrough:
                        record(4, **identity, decision="PENDING", advanced=False,
                               reason="target-goalie finishing-action/net-entry concessions not documented")
                        issue(4, "target-goalie finishing-mechanism evidence must be collected",
                              player_id=pid, game_id=gid, goalie_id=goalie)
                        continue
                    g4_pass = bool(aligned_mechanisms or g4_flags)
                    g4_status = (("PASS" if not aligned_walkthrough or any(m.get("scorer_net_entry_verified") for m in aligned_mechanisms) else "CARRY_FLAGGED") if aligned_mechanisms else
                                 "CARRY_FLAGGED" if g4_flags else "ELIMINATED")
                    record(4, **identity, decision=g4_status,
                           advanced=g4_pass, player_actions=own_actions,
                           target_goalie_concessions=[
                               {"action": action, "target": target}
                               for action, target in goalie_routes
                           ],
                           aligned_mechanisms=aligned_mechanisms, route_flags=g4_flags,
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
                        if aligned_walkthrough:
                            source_ref = play.get("historical_goal_reference") or {}
                            event = event_by_id.get((eid(source_ref.get("gameId")), eid(source_ref.get("eventId"))))
                            if ag.norm(play.get("shot_origin_zone")) != chosen_zone or not event:
                                continue
                            if eid(event.get("shooterId")) != pid or goal_id(event) not in {goal_id(e) for e in in_lane}:
                                continue
                            if ag.strength(event.get("strength")) != play.get("unit_kind"):
                                continue
                            aligned_targets = sorted(t for a, t in aligned_keys if a == action)
                            for aligned_target in aligned_targets:
                                access_routes.append(dict(route, play=dict(play,
                                    historical_net_entry_target=target or None, goalie_target=aligned_target),
                                    walkthrough_direct_match=True))
                            if not aligned_targets and any(f["action"] == action for f in g4_flags):
                                access_routes.append(dict(route, walkthrough_direct_match=False))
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
                    g5_status = ("CARRY_FLAGGED" if aligned_walkthrough and g5_pass
                                 and not any(r.get("walkthrough_direct_match") for r in access_routes)
                                 else "PASS" if g5_pass else "ELIMINATED")
                    record(5, **identity, decision=g5_status,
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
                        if aligned_walkthrough:
                            matches = ag.exact_defense_rows(
                                defense, selected_zone=chosen_zone, action=action,
                                hand=handedness, pos=pos, sourced_hand=sourced_goal_hand)
                            route = dict(route, walkthrough_defense=ag.defense_summary(matches))
                            defense_fit = [e for e in matches if not e.get("zoneBoundary")]
                            if not defense_fit:
                                incomplete_routes.append(action)
                        else:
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
                    g6_decision = ("CARRY_FLAGGED" if aligned_walkthrough and g6_pass
                                   and not any(r.get("walkthrough_direct_match") for r, _ in defense_routes)
                                   else "PASS" if g6_pass else
                                   "PENDING" if incomplete_routes else "ELIMINATED")
                    covered_games = (ledger.get("historical_coverage") or {}).get(opponent)
                    record(6, **identity, decision=g6_decision,
                           advanced=g6_pass, entering_routes=len(access_routes),
                           advancing_routes=len(defense_routes),
                           opponent=opponent, pending_actions=sorted(set(incomplete_routes)),
                           defense_sample_goal_count=len({goal_id(e) for e in defense if e.get("goalieId")}),
                           defense_sample_game_count=(len(set(covered_games)) if covered_games is not None
                                                      else len({eid(e.get("gameId")) for e in defense if e.get("goalieId")})),
                           defense_sample_final_game_ids=covered_games,
                           defense_sample_lane_annotated=sum(bool(ag.zone(e)) for e in defense if e.get("goalieId")),
                           defense_sample_action_annotated=sum(bool(ag.route_action(e)) for e in defense if e.get("goalieId")),
                           defensive_support=[{
                               "archetype_action": route_value(route["play"], "action"),
                               "shooter_hand": handedness, "shooter_position_group": pos,
                               "shot_origin_zone": chosen_zone,
                               "credited_concession_counts": route.get("walkthrough_defense"),
                               "direct_goalie_match": route.get("walkthrough_direct_match"),
                               "current_unit":route["play"].get("unit"),
                               "goal_event_ids": [list(goal_id(e)) for e in witnesses],
                               "sources": sorted({e["source"] for e in witnesses}),
                           } for route, witnesses in defense_routes])
                    if not g6_pass or ledger.get("stop_after_g6") is True:
                        continue
                    if aligned_walkthrough:
                        # Keep conditional G4 routes visible in G5/G6 without
                        # promoting them into unchanged downstream selection.
                        defense_routes = [(r, e) for r, e in defense_routes
                                          if r.get("walkthrough_direct_match")]
                        if not defense_routes:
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

    if ledger.get("stop_after_g6") is True:
        progression = {
            f"G{i}": {
                "entered": len(trace[f"G{i}"]["records"]),
                "passed": sum(r.get("decision") == "PASS" for r in trace[f"G{i}"]["records"]),
                "carried_with_flags": sum(r.get("decision") == "CARRY_FLAGGED" for r in trace[f"G{i}"]["records"]),
                "eliminated": sum(r.get("decision") == "ELIMINATED" for r in trace[f"G{i}"]["records"]),
                "pending": sum(r.get("decision") == "PENDING" for r in trace[f"G{i}"]["records"]),
            } for i in range(2, 7)
        }
        return {
            "date": date, "slate_date": date, "mode": mode, "stage": mode,
            "engine": "unrestricted-g0-g6-review", "as_of": ledger.get("as_of"),
            "gate_trace": {k: trace[k] for k in ("G0", "G1", "G2", "G3", "G4", "G5", "G6")},
            "gate_progression": progression, "core": [], "certified": False,
            "selection_status": "review_stopped_at_g6",
            "evidence_gaps": missing, "blocking_errors": blocking_errors,
            "edge_goalie_source_errors": ledger.get("edge_goalie_source_errors", {}),
        }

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
           selection_policy=("matchup survivors; independent scorer action capability matched to target-goalie action + net-entry concession; retain ties within four" if ledger.get("whole_slate") else "collective cumulative conclusions; unknown dimensions remain unknown; shared finishing roles retained; no weights, arbitrary rank cutoff, or game quota"))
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

