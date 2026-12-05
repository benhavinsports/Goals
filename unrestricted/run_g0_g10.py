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
    """Return independent goalie-concession profiles for BOTH attack sides.

    This is evidence intake only. Unrestricted G0 never selects one side or
    discards a matchup because the profiles tie or one side lacks a profile.
    """
    profiles = {}
    for side, other in (("home", "away"), ("away", "home")):
        goalie = eid(game.get(f"{other}_goalie"))
        observed = [e for e in goals if goalie and goalie == eid(e.get("goalieId"))
                    and all(signature(e))]
        profiles[side] = {signature(e) for e in observed}
    return profiles


def goal_id(goal):
    return (eid(goal.get("gameId")), eid(goal.get("eventId")))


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
    defense_ids = {goal_id(e) for e in defense_goals}
    witness("opponent_goalie_and_defense_same_play", [
        e for e in goalie_goals if goal_id(e) in defense_ids])
    witness("goalie_beaten_on_same_creation_route", [
        e for e in goalie_goals
        if route_value(e, "delivery") == route["creation"]
        and route_value(e, "opportunityOrigin") == route["origin"]])
    if setup_ids:
        def credited_creators(e):
            source_roles = e.get("creatorIds", [])
            ids = (source_roles if isinstance(source_roles, list) else [])
            return {eid(x) for x in (*ids, e.get("assist1PlayerId"), e.get("assist2PlayerId"))}
        witness("current_creator_credited_on_same_finish", [
            e for e in route["creation_goals"] if credited_creators(e) & setup_ids])
    return axes


def resolve_collectively(choices, established, record):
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
        profiles[key(p)].append(frozenset(axes))
        record(9, player=list(key(p)), route={"unit": route["unit"],
               "action": route["action"], "net_entry": route["target"]}, corroboration=axes)

    def covers(a, b):
        return bool(a and b) and all(any(right <= left for left in a) for right in b)

    rivals = {key(p): set() for p in choices}
    by_id = {key(p): p for p in choices}
    for winner in rivals:
        for challenger in rivals:
            a, b = profiles[winner], profiles[challenger]
            if winner != challenger and covers(a, b) and not covers(b, a):
                rivals[challenger].add(winner)
                record(9, better_supported=list(winner), challenger=list(challenger),
                       reason="route corroboration covers the challenger and adds direct evidence",
                       supporting_axes=sorted(set().union(*a)),
                       challenger_axes=sorted(set().union(*b)))
    remaining = set(rivals)
    selected = []
    while remaining:
        frontier = sorted(pid for pid in remaining if not (rivals[pid] & remaining))
        if not frontier or len(selected) + len(frontier) > 4:
            record(9, unresolved_boundary=[list(pid) for pid in frontier])
            return []
        selected.extend(frontier)
        record(9, selected_frontier=[list(pid) for pid in frontier])
        if len(selected) >= 3:
            return [by_id[pid] for pid in selected]
        remaining.difference_update(frontier)
    return []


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
        complete_game_ids = set()
        for game in games:
            gid = eid(game.get("game_id"))
            cutoff = utc_instant(game.get("start_utc"))
            if (not gid or ids[gid] != 1 or game.get("date") != date or not cutoff
                    or as_of >= cutoff or not receipt(game, as_of)
                    or game.get("mode") != mode
                    or (mode == "confirmed" and game.get("confirmed") is not True)
                    or not game.get("home_team")
                    or not game.get("away_team") or game.get("home_team") == game.get("away_team")
                    or not game.get("home_goalie") or not game.get("away_goalie")
                    or game.get("home_goalie") == game.get("away_goalie")):
                issue(0, "unverified or frozen game; this matchup is excluded from G9", blocking=False, game_id=gid)
                continue
            profiles = goalie_profiles_by_attack_side(game, goal_events)
            record(0, game_id=gid, attacking_sides=["home", "away"], source=game["source"],
                   goalie_profiles={side: sorted(profile) for side, profile in profiles.items()})
            complete_sides = set()
            for selected in ("home", "away"):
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
                    issue(1, "eligible skater census mismatch; this matchup is excluded from G9 until its full pool is sourced", blocking=False, game_id=gid)
                else:
                    complete_sides.add(selected)
                # Compare all verified skaters, including ones without a documented route.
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
                for p in eligible:
                    pid = p["player_id"]
                    identity = dict(game_id=gid, player_id=pid)
                    own = [e for e in goal_events if eid(e.get("shooterId")) == pid]
                    goalie_events = conceded
                    # G2: the player's finishing archetype comes from the player's
                    # complete credited-goal history. It is not filtered by tonight's
                    # proposed action; that matchup is evaluated separately at G4.
                    archetype = {
                        "credited_goal_ids": [list(goal_id(e)) for e in own],
                        "finishing_actions": sorted({signature(e)[0] for e in own if signature(e)[0]}),
                        "goalie_targets": sorted({signature(e)[1] for e in own if signature(e)[1]}),
                        "deliveries": sorted({route_value(e, "delivery") for e in own if route_value(e, "delivery")}),
                        "goal_zones": sorted({route_value(e, "goalZone") for e in own if route_value(e, "goalZone")}),
                        "evidence_status": "documented" if own else "unknown",
                    }
                    record(2, **identity, shooter_archetype=archetype)

                    handedness = route_value(p, "shoots")
                    plays = []
                    for route in projections[(gid, team, pid)]:
                        play = route["play"]
                        action, target = route_value(play, "action"), route_value(play, "goalie_target")
                        orientation = route_value(play, "shooting_orientation")
                        # G3 is independent of the proposed finishing mechanism:
                        # compare the player's documented hand/orientation with
                        # goalie concessions by shooter hand across all actions.
                        normalized_hand = {"l": "left", "r": "right"}.get(handedness, handedness)
                        normalized_orientation = {"l": "left", "r": "right"}.get(orientation, orientation)
                        hand_concessions = [
                            e for e in goalie_events
                            if route_value(e, "shooterHandedness") in (normalized_hand, handedness)
                        ] if normalized_hand else []
                        hand_supported = bool(
                            normalized_hand in {"left", "right"}
                            and normalized_orientation == normalized_hand
                        )
                        record(3, **identity, opportunity_action=action or None,
                               player_hand=normalized_hand or None,
                               opportunity_orientation=normalized_orientation or None,
                               goalie_concession_goal_ids=[list(goal_id(e)) for e in hand_concessions],
                               alignment="documented" if hand_supported else "unknown")

                        # G4: compare the specific finishing action and net-entry
                        # target against the player's own finishes and this goalie's
                        # actual concessions. No handedness condition is applied here.
                        own_mechanism = [e for e in own if action and signature(e)[0] == action]
                        goalie_mechanism = [
                            e for e in goalie_events
                            if action and target and signature(e) == (action, target)
                        ]
                        mechanism = {
                            "action": action or None, "goalie_target": target or None,
                            "player_goal_ids": [list(goal_id(e)) for e in own_mechanism],
                            "goalie_concession_ids": [list(goal_id(e)) for e in goalie_mechanism],
                            "status": ("corroborated" if own_mechanism and goalie_mechanism
                                       else "player_only" if own_mechanism
                                       else "goalie_only" if goalie_mechanism else "unknown"),
                        }
                        record(4, **identity, finishing_mechanism=mechanism)

                        # G5: current deployment/access only. It does not decide
                        # whether the player uniquely owns a shared finishing role.
                        deployed_finishers = sorted({eid(x) for x in route["finishing_player_ids"] if eid(x)})
                        deployment_supported = bool(
                            play.get("unit") and play.get("source")
                            and pid in deployed_finishers
                        )
                        deployment = {
                            "unit": play.get("unit"), "source": play.get("source"),
                            "finishing_role": play.get("finishing_role", "finisher"),
                            "deployed_finisher_ids": deployed_finishers,
                            "access": "documented" if deployment_supported else "unknown",
                        }
                        record(5, **identity, deployment=deployment)

                        # G6: defensive interaction is measured from opponent
                        # concessions, independently of the goalie's route.
                        origin = route_value(play, "opportunity_origin")
                        breakdown = route_value(play, "defensive_breakdown")
                        defense_fit = [
                            e for e in defense
                            if origin and breakdown
                            and route_value(e, "opportunityOrigin") == origin
                            and route_value(e, "defensiveBreakdown") == breakdown
                        ]
                        defensive = {
                            "opportunity_origin": origin or None,
                            "defensive_breakdown": breakdown or None,
                            "concession_goal_ids": [list(goal_id(e)) for e in defense_fit],
                            "status": "documented" if defense_fit else "unknown",
                        }
                        record(6, **identity, defensive_interaction=defensive)

                        # G7: puck creation traces delivery and setup contribution.
                        # It does not reuse G4's action match as its evidence test.
                        creation = route_value(play, "creation")
                        creation_fit = [
                            e for e in own
                            if creation and route_value(e, "delivery") == creation
                        ]
                        setup_ids = sorted({eid(x) for x in route["setup_player_ids"] if eid(x)})
                        if play.get("setup_role"):
                            setup_supported = bool(setup_ids)
                        else:
                            setup_supported = creation in {"self_created", "self_recovery", "own_rebound"}
                        creation_evidence = {
                            "creation_type": creation or None,
                            "setup_player_ids": setup_ids,
                            "player_creation_goal_ids": [list(goal_id(e)) for e in creation_fit],
                            "status": ("documented" if creation_fit and setup_supported
                                       else "partial" if creation_fit or setup_supported else "unknown"),
                        }
                        record(7, **identity, puck_creation=creation_evidence)

                        # G8: finishing ownership identifies finishers, facilitators,
                        # shared assignments and challengers. It is not a deployment
                        # gate and never imposes teammate exclusivity.
                        ownership_status = (
                            "shared_finishing_role" if len(deployed_finishers) > 1
                            else "recipient_identified" if deployed_finishers == [pid]
                            else "unresolved"
                        )
                        ownership = {
                            "finishing_player_ids": deployed_finishers,
                            "setup_player_ids": setup_ids,
                            "player_owns_finish": pid in deployed_finishers,
                            "shared": len(deployed_finishers) > 1,
                            "status": ownership_status,
                        }
                        record(8, **identity, finishing_ownership=ownership)

                        # Compatibility projection consumed by the existing G9
                        # collective resolver. Each fact is sourced from its own
                        # gate record above; G9 itself is intentionally unchanged.
                        facts = {
                            "finisher_history": bool(own),
                            "goalie_concession": bool(goalie_mechanism),
                            "shooting_orientation": hand_supported,
                            "defense": bool(defense_fit),
                            "puck_creation": bool(creation_fit and setup_supported),
                            "deployment": deployment_supported,
                            "independent_recipient": ownership_status == "recipient_identified",
                        }
                        entry = dict(action=action, target=target, creation=creation,
                                     origin=origin, facts=facts, status=route["status"],
                                     unit=play["unit"], source=play["source"],
                                     setup_player_ids=setup_ids,
                                     finishing_player_ids=deployed_finishers,
                                     scorer_goals=own_mechanism, goalie_goals=goalie_mechanism,
                                     defense_goals=defense_fit, creation_goals=creation_fit)
                        plays.append(entry)
                    row = dict(p, routes=plays, opponent=opponent, start_utc=game["start_utc"],
                               pool_complete=complete, confirmed=mode == "confirmed" and p.get("confirmed") is True)
                    contenders.append(row)
            if complete_sides == {"home", "away"}:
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
    selected = resolve_collectively(choices, candidate_routes, compare_record) if len(choices) > 4 else choices
    resolved = 3 <= len(selected) <= 4 and not duplicate_players and not blocking_errors
    if len(choices) < 3:
        issue(9, "collective evidence currently identifies fewer than three distinct recipients",
              candidate_count=len(choices))
    elif not selected:
        issue(9, "collective evidence remains incomparable at the Core cutoff; no arbitrary cutoff applied",
              candidate_count=len(choices))
    record(9, evaluated=[[p["game_id"], p["player_id"]] for p in contenders],
           complete_pool_games=sorted(complete_game_ids),
           candidate_profiles=collective_profiles,
           supported=[[p["game_id"], p["player_id"]] for p in choices],
           selected=[[p["game_id"], p["player_id"]] for p in selected] if resolved else [],
           resolved=resolved,
           selection_policy="collective cumulative conclusions; unknown dimensions remain unknown; shared finishing roles retained; no weights, arbitrary rank cutoff, or game quota")
    trace["G9"]["records"].extend(comparison_records)
    core = selected if resolved else []
    record(10, player_ids=[p["player_id"] for p in core], assembled=bool(core),
           exact_G9_decisions_preserved=True)
    return {"date": date, "slate_date": date, "as_of": ledger.get("as_of"),
            "stage": mode, "mode": mode, "core": core,
            "games": [{"game_id": eid(g.get("game_id")), "start_utc": g.get("start_utc"),
                       "confirmed": mode == "confirmed" and g.get("confirmed") is True}
                      for g in games],
            "gate_trace": trace, "missing_evidence": missing, "blocking_errors": blocking_errors, "evaluated": contenders,
            "selection_status": "assembled" if core else "unresolved",
            "certified": bool(core), "certification_scope": "source-backed supplied snapshot; not independently collected", "engine": "unrestricted-g0-g10"}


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
