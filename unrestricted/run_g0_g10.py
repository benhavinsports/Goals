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


def target_side(game, goals):
    profiles = {}
    for side, other in (("home", "away"), ("away", "home")):
        goalie = eid(game.get(f"{other}_goalie"))
        observed = [e for e in goals if goalie and goalie == eid(e.get("goalieId"))
                    and all(signature(e))]
        profiles[side] = {signature(e) for e in observed}
    # No volume, league rank, arbitrary goalie tiebreak, or second attacking side.
    if not all(profiles.values()):
        return None, profiles
    for side, other in (("home", "away"), ("away", "home")):
        if profiles[side] > profiles[other]:
            return side, profiles
    return None, profiles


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
    for p, route in established:
        if not route["facts"]["independent_recipient"]:
            continue
        axes = evidence_axes(route)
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

    def record(gate, **row):
        trace[f"G{gate}"]["records"].append(row)

    def issue(gate, reason, **keys):
        missing.append(dict(gate=f"G{gate}", reason=reason, **keys))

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
            issue(2, "conflicting credited goal records", goal_ids=contradictions)
        ids = Counter(eid(g.get("game_id")) for g in games)
        roster_keys = Counter((eid(p.get("game_id")), eid(p.get("team")), eid(p.get("player_id")))
                              for p in roster)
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
                issue(0, "unverified or frozen game", game_id=gid)
                continue
            selected, profiles = target_side(game, goal_events)
            record(0, game_id=gid, attacking_side=selected, source=game["source"],
                   goalie_profiles={side: sorted(profile) for side, profile in profiles.items()})
            if not selected:
                issue(0, "actual concession profiles do not distinguish one goalie", game_id=gid)
                continue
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
                issue(1, "eligible skater census mismatch or missing source", game_id=gid)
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
                record(2, **identity, goal_ids=[(e["gameId"], e["eventId"]) for e in own],
                       actions=sorted({signature(e)[0] for e in own if signature(e)[0]}))
                handedness = route_value(p, "shoots")
                record(3, **identity, shoots=handedness or None, source=p["source"],
                       independent_goal_handedness=sorted({route_value(e, "shooterHandedness")
                                                           for e in own
                                                           if route_value(e, "shooterHandedness")}))
                plays = []
                for route in projections[(gid, team, pid)]:
                    play = route["play"]
                    action, target = route_value(play, "action"), route_value(play, "goalie_target")
                    hands = route_value(play, "shooting_orientation")
                    own_fit = [e for e in own if action and signature(e)[0] == action]
                    goalie_fit = [
                        e for e in conceded if action and target and signature(e) == (action, target)]
                    origin = route_value(play, "opportunity_origin")
                    breakdown = route_value(play, "defensive_breakdown")
                    creation = route_value(play, "creation")
                    defense_fit = [e for e in defense if origin and breakdown
                                   and route_value(e, "opportunityOrigin") == origin
                                   and route_value(e, "defensiveBreakdown") == breakdown]
                    creation_fit = [e for e in own_fit if creation and
                                    route_value(e, "delivery") == creation]
                    setup = route["setup_player_ids"]
                    setup_supported = bool(setup) if play.get("setup_role") else (
                        creation in {"self_created", "self_recovery", "own_rebound"})
                    hand_supported = (
                        handedness in {"left", "right", "l", "r"} and
                        {"l": "left", "r": "right"}.get(handedness, handedness) ==
                        {"l": "left", "r": "right"}.get(hands, hands))
                    facts = {
                        "finisher_history": bool(own_fit), "goalie_concession": bool(goalie_fit),
                        "shooting_orientation": hand_supported, "defense": bool(defense_fit),
                        "puck_creation": bool(creation_fit and setup_supported),
                        "deployment": bool(play.get("unit")) and route["status"] != "setup_unresolved",
                        "independent_recipient": route["status"] == "recipient_identified",
                    }
                    entry = dict(action=action, target=target, creation=creation,
                                 origin=origin, facts=facts, status=route["status"],
                                 unit=play["unit"], source=play["source"],
                                 setup_player_ids=setup,
                                 finishing_player_ids=route["finishing_player_ids"],
                                 scorer_goals=own_fit, goalie_goals=goalie_fit, defense_goals=defense_fit,
                                 creation_goals=creation_fit)
                    plays.append(entry)
                ix = ((4, "mechanism", ("action", "target", "scorer_goals", "goalie_goals")),
                      (5, "current_access", ("unit", "source", "status")),
                      (6, "defense", ("origin", "defense_goals")),
                      (7, "creation", ("creation", "setup_player_ids", "creation_goals")),
                      (8, "recipient", ("target", "finishing_player_ids", "facts")))
                for gate, key, fields in ix:
                    record(gate, **identity, **{key: [{f: route[f] for f in fields} for route in plays]})
                row = dict(p, routes=plays, opponent=opponent, start_utc=game["start_utc"],
                           confirmed=mode == "confirmed" and p.get("confirmed") is True)
                contenders.append(row)
    # G9 considers every skater. Unknown remains visible rather than negative
    # evidence. A route can be called established only as a positive conjunction;
    # selection is collective, not 9 successive player eliminations.
    established = []
    for p in contenders:
        for route in p["routes"]:
            facts = route["facts"]
            independently_supported = all(v for k, v in facts.items() if k != "independent_recipient")
            if independently_supported:
                established.append((p, route))
                if not facts["independent_recipient"]:
                    key = (p["game_id"], p["team"], route["unit"], route["action"],
                           route["target"], tuple(sorted(route["finishing_player_ids"])))
                    roles[key].add(p["player_id"])
    independent = {(p["game_id"], p["player_id"]) for p, r in established
                   if r["facts"]["independent_recipient"]}
    contested = set()
    for key, supported in sorted(roles.items()):
        occupants = set(key[-1])
        # Absence of another skater's data is not a negative finding. Shared
        # projection does not establish ownership without independent evidence.
        contested.update((key[0], pid) for pid in (occupants & supported)
                         if (key[0], pid) not in independent)
        record(9, game_id=key[0], action=key[3], target=key[4],
               shared_role_alternatives=sorted(occupants),
               credited_route_support=sorted(supported))
    choices = list({(p["game_id"], p["player_id"]): p for p, route in established
                    if (p["game_id"], p["player_id"]) not in contested}.values())
    if contested:
        issue(9, "shared finishing route lacks independent distinction",
              contenders=sorted(contested))
    # Resolve the full slate without an arbitrary player-name, volume or order tiebreak.
    if len({p["player_id"] for p in choices}) != len(choices):
        issue(9, "same skater appears in multiple games")
    comparison_start = len(trace["G9"]["records"])
    selections = resolve_collectively(choices, established, record) if len(choices) > 4 else choices
    if not 3 <= len(selections) <= 4:
        issue(9, "collective evidence does not resolve a complete three- or four-player Core")
    record(9, evaluated=[[p["game_id"], p["player_id"]] for p in contenders],
           supported=[[p["game_id"], p["player_id"]] for p in choices],
           selected=[[p["game_id"], p["player_id"]] for p in selections],
           resolved=not missing)
    trace["G9"]["records"].insert(comparison_start, trace["G9"]["records"].pop())
    core = selections if not missing else []
    record(10, player_ids=[p["player_id"] for p in core], assembled=bool(core))
    return {"date": date, "slate_date": date, "as_of": ledger.get("as_of"),
            "stage": mode, "mode": mode, "core": core,
            "games": [{"game_id": eid(g.get("game_id")), "start_utc": g.get("start_utc"),
                       "confirmed": mode == "confirmed" and g.get("confirmed") is True}
                      for g in games],
            "gate_trace": trace, "missing_evidence": missing, "evaluated": contenders,
            "selection_status": "assembled" if core else "unresolved",
            "certified": bool(core), "certification_scope": "source-backed supplied snapshot; not independently collected"}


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
