"""Unrestricted G0–G10 runner for source-backed pregame evidence snapshots."""
import argparse
from collections import Counter, defaultdict
import json

try:
    from .unrestricted_blender import current_routes, route_value, utc_instant
except ImportError:  # direct CLI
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
    return (route_value(goal, "finishingAction"), route_value(goal, "goalieTarget"))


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
    """Compare the full opposing goalie + team-defense concession profile."""
    profiles = {}
    for side, other in (("home", "away"), ("away", "home")):
        goalie = eid(game.get(f"{other}_goalie"))
        opponent_team = eid(game.get(f"{other}_team"))
        goalie_goals = [e for e in goals if goalie and goalie == eid(e.get("goalieId"))]
        team_goals = [e for e in goals
                      if opponent_team and opponent_team == eid(e.get("againstTeamId"))]
        breakdown_goals = [e for e in team_goals if route_value(e, "defensiveBreakdown")]
        profiles[side] = {
            "target_goalie_id": goalie,
            "opponent_team": opponent_team,
            "goalie_goals_conceded": len({goal_id(e) for e in goalie_goals}),
            "team_goals_conceded": len({goal_id(e) for e in team_goals}),
            "defensive_breakdown_events": len({goal_id(e) for e in breakdown_goals}),
            "defensive_breakdown_types": sorted({
                str(route_value(e, "defensiveBreakdown")) for e in breakdown_goals
            }),
            "goalie_goal_event_ids": [list(goal_id(e)) for e in goalie_goals],
            "defensive_breakdown_goal_event_ids": [list(goal_id(e)) for e in breakdown_goals],
        }
    return profiles


def select_attack_side(profiles, opponent_vulnerability=None):
    """G0 always compares the full opponent; a route/zone tie is not a stop.

    Route breadth and target-zone breadth are compared when BOTH goalie
    branches have documented routes. An empty route profile is not treated as
    proof of zero weakness: it falls through to actual credited goals allowed.
    If route evidence ties or is not comparable, compare goalie goals conceded,
    then documented team defensive breakdowns and team goals conceded.
    """
    home, away = profiles.get("home", set()), profiles.get("away", set())
    if home and away:
        if len(home) != len(away):
            return "home" if len(home) > len(away) else "away"
        home_zones = len({target for _, target in home if target})
        away_zones = len({target for _, target in away if target})
        if home_zones != away_zones:
            return "home" if home_zones > away_zones else "away"

    vulnerability = opponent_vulnerability or {}
    home_v = vulnerability.get("home", {})
    away_v = vulnerability.get("away", {})
    home_goalie_goals = home_v.get("goalie_goals_conceded", 0)
    away_goalie_goals = away_v.get("goalie_goals_conceded", 0)
    if home_goalie_goals != away_goalie_goals:
        return "home" if home_goalie_goals > away_goalie_goals else "away"

    def defensive_profile(value):
        return (
            value.get("defensive_breakdown_events", 0),
            len(value.get("defensive_breakdown_types", [])),
            value.get("team_goals_conceded", 0),
        )

    home_defense = defensive_profile(home_v)
    away_defense = defensive_profile(away_v)
    if home_defense != away_defense:
        return "home" if home_defense > away_defense else "away"
    return None


def attack_side_selection_basis(profiles, opponent_vulnerability, selected_side):
    if selected_side is None:
        return "additional source-backed goalie/defense comparison required; route/zone equality is not terminal"
    home, away = profiles.get("home", set()), profiles.get("away", set())
    if home and away:
        if len(home) != len(away):
            return "more distinct credited finishing-action/net-entry concession routes"
        home_zones = len({target for _, target in home if target})
        away_zones = len({target for _, target in away if target})
        if home_zones != away_zones:
            return "more distinct net-entry target zones"
    home_v = opponent_vulnerability.get("home", {})
    away_v = opponent_vulnerability.get("away", {})
    if home_v.get("goalie_goals_conceded", 0) != away_v.get("goalie_goals_conceded", 0):
        return "more actual credited goals conceded by the target goalie"
    home_defense = (
        home_v.get("defensive_breakdown_events", 0),
        len(home_v.get("defensive_breakdown_types", [])),
        home_v.get("team_goals_conceded", 0),
    )
    away_defense = (
        away_v.get("defensive_breakdown_events", 0),
        len(away_v.get("defensive_breakdown_types", [])),
        away_v.get("team_goals_conceded", 0),
    )
    return "weaker documented team-defense concession profile" if home_defense != away_defense else "source-backed opponent vulnerability comparison"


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
    # G6 is independent of G4. A documented defensive failure on
    # this origin can inform G9 without being the same goal as the
    # target-goalie's exact finishing/entry concession.
    witness("opponent_defensive_breakdown_on_same_origin", defense_goals)
    defense_ids = {goal_id(e) for e in defense_goals}
    witness("opponent_goalie_and_defense_same_play", [
        e for e in goalie_goals if goal_id(e) in defense_ids])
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
    matchup_winners = []
    for gid, members in sorted(grouped.items()):
        frontier = sorted(pid for pid in members if not (rivals[pid] & members))
        record(9, matchup_game_id=gid, matchup_frontier=[list(pid) for pid in frontier],
               matchup_survivor=list(frontier[0]) if len(frontier) == 1 else None,
               matchup_candidates=[list(pid) for pid in sorted(members)])
        if len(frontier) == 1:
            matchup_winners.append(frontier[0])
    if whole_slate:
        # Cross-game comparison is a new decision, not an elimination of
        # matchup ownership. Compare documented finishing mechanisms and
        # their target goalie's concession, then the latest exact route
        # witness when the direct evidence category is equal.
        tiers = defaultdict(list)
        route_witnesses = defaultdict(list)
        for p, route, conclusion in established:
            pid = key(p)
            own = [e for e in route["scorer_goals"]
                   if route_value(e, "goalieTarget") == route["target"]]
            conceded = route["goalie_goals"]
            if own or conceded:
                direct = bool(own and conceded)
                latest = max((str(e.get("date") or "") for e in own+conceded), default="")
                route_witnesses[pid].append((direct, bool(own), latest))
        for pid in matchup_winners:
            witnesses = route_witnesses[pid]
            if not witnesses:
                continue
            category = max(witnesses)
            tiers[category].append(pid)
            record(9, core_candidate=list(pid), direct_scorer_goalie_route=category[0],
                   own_exact_net_entry=category[1], latest_route_witness_date=category[2])
        selected = []
        for category in sorted(tiers, reverse=True):
            frontier = sorted(tiers[category])
            if len(selected)+len(frontier)>4:
                record(9, unresolved_boundary=[list(pid) for pid in frontier],
                       already_selected=[list(pid) for pid in selected])
                break
            selected.extend(frontier)
            record(9, selected_frontier=[list(pid) for pid in frontier],
                   reason="matchup survivor comparison: exact scorer and opposing goalie route, then exact finishing witness date")
            if len(selected)>=3:
                break
        return [by_id[pid] for pid in selected] if 3<=len(selected)<=4 else []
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
    contenders = []
    eligible_census = []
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
                   source=game["source"],
                   goalie_profiles={side: sorted(profile) for side, profile in profiles.items()})
            if selected_side is None:
                issue(0, "additional source-backed goalie/defense comparison required after route, zone, goalie-goal and defensive-breakdown review",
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
                                   and (mode != "confirmed" or p.get("confirmed") is True)
                                   and receipt(p, as_of) and eid(p.get("goalie")) == goalie
                                   and roster_keys[(gid, team, eid(p["player_id"]))] == 1]
                observed = {eid(p["player_id"]) for p in verified_roster}
                complete = bool(expected) and len(set(expected)) == len(expected) and (
                    set(expected) == observed == roster_ids)
                record(1, game_id=gid, team=team, eligible_player_ids=sorted(observed), complete=complete)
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
                target_actions = {signature(e)[0] for e in conceded if all(signature(e))}
                for p in eligible:
                    eligible_census.append(dict(p))
                    pid = p["player_id"]
                    identity = dict(game_id=gid, player_id=pid)
                    own = [e for e in goal_events if eid(e.get("shooterId")) == pid]
                    own_actions = {signature(e)[0] for e in own if signature(e)[0]}
                    aligned_actions = sorted(own_actions & target_actions)
                    record(2, **identity, advanced=bool(aligned_actions), aligned_actions=aligned_actions,
                           decision="aligned_archetype" if aligned_actions else "no_documented_archetype_alignment",
                           shooter_archetype={
                        "credited_goal_ids": [list(goal_id(e)) for e in own],
                        "finishing_actions": sorted({signature(e)[0] for e in own if signature(e)[0]}),
                        "net_entry_targets": sorted({signature(e)[1] for e in own if signature(e)[1]}),
                        "creation_deliveries": sorted({route_value(e, "delivery") for e in own
                                                       if route_value(e, "delivery")}),
                        "goal_zones": sorted({route_value(e, "goalZone") for e in own
                                              if route_value(e, "goalZone")}),
                        "status": "documented" if own else "unknown",
                    })
                    if not aligned_actions:
                        continue
                    hand_source = p.get("shoots_source") or p.get("source")
                    hand_published_at = p.get("shoots_published_at") or p.get("published_at")
                    raw_hand = str(route_value(p, "shoots") or "").strip().lower()
                    handedness = {"l": "left", "r": "right"}.get(raw_hand, raw_hand)
                    hand_receipt = receipt(
                        {"source": hand_source, "published_at": hand_published_at}, as_of
                    )
                    if not hand_receipt or handedness not in {"left", "right"}:
                        handedness = None

                    def sourced_goal_hand(event):
                        raw = str(event.get("shooterHandedness") or "").strip().lower()
                        value = {"l": "left", "r": "right"}.get(raw, raw)
                        if value not in {"left", "right"} or not receipt(
                            {"source": event.get("shooterHandednessSource"),
                             "published_at": event.get("shooterHandednessPublishedAt")}, as_of
                        ):
                            return None
                        return value

                    own_handedness = sorted({h for e in own if (h := sourced_goal_hand(e))})
                    conceded_handedness = sorted({h for e in conceded if (h := sourced_goal_hand(e))})
                    handedness_supported = bool(handedness and handedness in conceded_handedness)
                    record(3, **identity, advanced=handedness_supported,
                           decision="aligned_handedness" if handedness_supported else "no_documented_handedness_alignment",
                           shoots=handedness, source=hand_source,
                           published_at=hand_published_at,
                           player_goal_handedness=own_handedness,
                           opposing_goalie_concession_handedness=conceded_handedness,
                           hand_matches_target_goalie_concession=handedness_supported,
                           interpretation="candidate hand must match a handedness on a credited goal conceded by the target goalie; no shot-attempt proxy or self-comparison")
                    if not handedness_supported:
                        continue
                    plays = []
                    for route in projections[(gid, team, pid)]:
                        play = route["play"]
                        action, target = route_value(play, "action"), route_value(play, "goalie_target")
                        own_fit = [e for e in own if action and signature(e)[0] == action]
                        goalie_fit = [
                            e for e in conceded if action and target and signature(e) == (action, target)]
                        origin = route_value(play, "opportunity_origin")
                        breakdown = route_value(play, "defensive_breakdown")
                        creation = route_value(play, "creation")
                        # Own route origin and opponent failure are separate evidence.
                        # Require a documented breakdown by tonight's opponent on
                        # the same origin. Do not require the scorer's past opponent
                        # to have made that exact mistake; do respect an explicitly
                        # stated defensive interaction on the projected route.
                        defense_fit = [e for e in defense if origin
                                       and route_value(e, "opportunityOrigin") == origin
                                       and route_value(e, "defensiveBreakdown")
                                       and (not breakdown or route_value(e, "defensiveBreakdown") == breakdown)]
                        opponent_breakdowns = sorted({route_value(e, "defensiveBreakdown")
                                                       for e in defense_fit})
                        setup = route["setup_player_ids"]
                        setup_ids = {eid(x) for x in setup}
                        goal_ref = play.get("historical_goal_reference") or {}
                        goal_ref_key = (eid(goal_ref.get("gameId")), eid(goal_ref.get("eventId")))
                        def setup_credited_on_finish(event):
                            assists = {eid(event.get("assist1PlayerId")), eid(event.get("assist2PlayerId"))}
                            same_event = not all(goal_ref_key) or goal_id(event) == goal_ref_key
                            return bool(setup_ids & assists) and same_event
                        # G7 traces the actual setup-to-finisher chain. A credited
                        # assist from a current projected setup teammate is direct
                        # evidence even when the recap did not label a delivery type.
                        creation_fit = [
                            e for e in own
                            if (creation and route_value(e, "delivery") == creation)
                            or setup_credited_on_finish(e)
                        ]
                        setup_supported = bool(setup) if play.get("setup_role") else (
                            creation in {"self_created", "self_recovery", "own_rebound"})
                        hand_supported = handedness_supported
                        facts = {
                            "finisher_history": bool(own_fit), "goalie_concession": bool(goalie_fit),
                            "shooting_orientation": hand_supported, "defense": bool(defense_fit),
                            "puck_creation": bool(creation_fit and setup_supported),
                            "deployment": bool(play.get("unit")) and
                                pid in {eid(x) for x in route["finishing_player_ids"]},
                            "independent_recipient": route["status"] == "recipient_identified",
                        }
                        entry = dict(action=action, target=target, creation=creation,
                                     origin=origin, breakdown=breakdown,
                                     opponent_breakdowns=opponent_breakdowns, facts=facts, status=route["status"],
                                     unit=play["unit"], source=play["source"],
                                     setup_status=route["setup_status"],
                                     setup_player_ids=setup,
                                     finishing_player_ids=route["finishing_player_ids"],
                                     scorer_goals=own_fit, goalie_goals=goalie_fit, defense_goals=defense_fit,
                                     creation_goals=creation_fit)
                        plays.append(entry)
                    ix = ((4, "mechanism", ("action", "target", "scorer_goals", "goalie_goals")),
                          (5, "current_access", ("unit", "source", "status", "finishing_player_ids")),
                          (6, "defense", ("origin", "breakdown", "opponent_breakdowns", "defense_goals")),
                          (7, "creation", ("creation", "setup_status", "setup_player_ids", "creation_goals")),
                          (8, "recipient", ("target", "status", "setup_player_ids",
                                            "finishing_player_ids", "facts")))
                    # Preserve the same route across gates, without treating missing
                    # documentation as proof of incompatibility.
                    def qualifies(gate, route):
                        facts = route["facts"]
                        if gate == 4:
                            return facts["finisher_history"] and facts["goalie_concession"]
                        if gate == 5:
                            return facts["deployment"]
                        if gate == 6:
                            return facts["defense"]
                        if gate == 7:
                            return facts["puck_creation"]
                        return (pid in {eid(x) for x in route["finishing_player_ids"]}
                                and route["status"] in ("recipient_identified", "shared_finishing_role", "projected_candidate"))
                    for gate, key, fields in ix:
                        passing = [route for route in plays if qualifies(gate, route)]
                        record(gate, **identity, advanced=bool(passing),
                               decision="route_alignment_established" if passing else "no_documented_route_alignment",
                               entering_routes=len(plays), advancing_routes=len(passing),
                               **{key: [{f: route[f] for f in fields} for route in plays]})
                        plays = passing
                        if not plays:
                            break
                    if not plays:
                        continue
                    row = dict(p, routes=plays, opponent=opponent, start_utc=game["start_utc"],
                               pool_complete=complete, confirmed=mode == "confirmed" and p.get("confirmed") is True)
                    contenders.append(row)
                if complete:
                    complete_game_ids.add(gid)

    # G9 compares only recipients with continuous G2–G8 alignment.
    # Shared finishing roles remain eligible if their routes survive G8.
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
                facts["finisher_history"] and facts["goalie_concession"]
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
           selection_policy=("matchup survivors; direct scorer-to-goalie route corroboration, then latest exact route witness; retain ties within four" if ledger.get("whole_slate") else "collective cumulative conclusions; unknown dimensions remain unknown; shared finishing roles retained; no weights, arbitrary rank cutoff, or game quota"))
    trace["G9"]["records"].extend(comparison_records)
    core = selected if resolved else []
    record(10, player_ids=[p["player_id"] for p in core], assembled=bool(core),
           exact_G9_decisions_preserved=True)
    return {"date": date, "slate_date": date, "as_of": ledger.get("as_of"),
            "stage": mode, "mode": mode, "core": core,
            "matchup_survivors": matchup_survivors, "collective_frontier": collective_frontier,
            "evaluation_window": "whole_slate" if ledger.get("whole_slate") else "pregame",
            "pregame": bool(as_of and games and all(utc_instant(x.get("start_utc")) and as_of < utc_instant(x["start_utc"]) for x in games)),
            "games": [{"game_id": eid(g.get("game_id")), "start_utc": g.get("start_utc"),
                       "confirmed": mode == "confirmed" and g.get("confirmed") is True}
                      for g in games],
            "gate_trace": trace, "missing_evidence": missing, "blocking_errors": blocking_errors,
            "eligible_census": eligible_census, "evaluated": contenders,
            "gate_progression": {f"G{i}": {
                "entered": len(trace[f"G{i}"]["records"]),
                "advanced": sum(row.get("advanced") is True for row in trace[f"G{i}"]["records"])
            } for i in range(2, 9)},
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
