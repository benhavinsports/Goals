"""Sequential production G0-G10 execution for the Unrestricted Blender.

Each gate receives only the previous gate's PASS set. Documented mismatches
are eliminated; missing or incomplete evidence is PENDING and remains in a
separate research queue, never silently converted to a negative.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import date as Date, timedelta

try:
    from . import run_g0_g10 as base
except ImportError:
    import sys
    base = sys.modules.get("__main__")
    if base is None or not hasattr(base, "GATES"):
        import run_g0_g10 as base


def _edge_zone_map(profile, kind, as_of):
    if not isinstance(profile, dict) or not base.receipt(profile, as_of):
        return None
    if profile.get("kind") != kind.upper():
        return None
    rows = profile.get("zones")
    if not isinstance(rows, list) or not rows:
        return None
    key = "goals_against" if kind == "goalie" else "goals"
    zones = {}
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get("area"), str):
            return None
        value = row.get(key)
        if type(value) is not int or value < 0:
            return None
        area = row["area"].strip()
        if not area or area in zones:
            return None
        zones[area] = value
    return zones


def _event_action(event):
    raw = str(base.route_value(event, "finishingAction")
              or base.route_value(event, "officialShotType") or "").strip().lower()
    return {
        "tip-in": "deflection", "tip_in": "deflection", "deflected": "deflection",
        "one-timer": "one_timer", "one timer": "one_timer",
        "wrist shot": "wrist", "snap shot": "snap", "slap shot": "slap",
    }.get(raw, raw.replace(" ", "_"))


def _goal_hand(event, as_of):
    raw = str(event.get("shooterHandedness") or "").strip().lower()
    hand = {"l": "left", "r": "right"}.get(raw, raw)
    if hand not in {"left", "right"}:
        return None
    if not base.receipt({
        "source": event.get("shooterHandednessSource"),
        "published_at": event.get("shooterHandednessPublishedAt"),
    }, as_of):
        return None
    return hand


def _goalie_edge_score(profile, as_of):
    zones = _edge_zone_map(profile, "goalie", as_of)
    if zones is None:
        return None
    positive = {area: goals for area, goals in zones.items() if goals > 0}
    return {
        "zones": zones,
        "total_goals_against": sum(zones.values()),
        "weakest_zone_goals_against": max(zones.values(), default=0),
        "weakest_zones": sorted(
            area for area, goals in zones.items()
            if goals == max(zones.values(), default=0) and goals > 0
        ),
        "positive_goal_zones": positive,
        "source": profile["source"],
        "published_at": profile["published_at"],
    }


def _select_attack_side(profiles, vulnerability):
    home = vulnerability.get("home", {})
    away = vulnerability.get("away", {})
    h = home.get("edge_goal_profile")
    a = away.get("edge_goal_profile")
    if h and a:
        hs = (h["weakest_zone_goals_against"], h["total_goals_against"],
              len(h["positive_goal_zones"]))
        aws = (a["weakest_zone_goals_against"], a["total_goals_against"],
               len(a["positive_goal_zones"]))
        if hs != aws:
            return "home" if hs > aws else "away"
    # G0 is goalie-target selection only. Team-defense comparisons belong to G6.
    home, away = profiles.get("home", set()), profiles.get("away", set())
    if home and away:
        if len(home) != len(away):
            return "home" if len(home) > len(away) else "away"
        home_zones = len({target for _, target in home if target})
        away_zones = len({target for _, target in away if target})
        if home_zones != away_zones:
            return "home" if home_zones > away_zones else "away"
    hv = vulnerability.get("home", {})
    av = vulnerability.get("away", {})
    if hv.get("goalie_goals_conceded", 0) != av.get("goalie_goals_conceded", 0):
        return "home" if hv.get("goalie_goals_conceded", 0) > av.get("goalie_goals_conceded", 0) else "away"
    return None


def _selection_basis(vulnerability, profiles, selected):
    if selected is None:
        return "no goalie-only weakness difference established from NHL EDGE credited goals and official goalie concessions"
    h = vulnerability.get("home", {}).get("edge_goal_profile")
    a = vulnerability.get("away", {}).get("edge_goal_profile")
    if h and a:
        hs = (h["weakest_zone_goals_against"], h["total_goals_against"],
              len(h["positive_goal_zones"]))
        aws = (a["weakest_zone_goals_against"], a["total_goals_against"],
               len(a["positive_goal_zones"]))
        if hs != aws:
            return "target goalie conceded more credited goals in its weakest NHL EDGE rink area, then total credited goals against"
    home, away = profiles.get("home", set()), profiles.get("away", set())
    if home and away and len(home) != len(away):
        return "target goalie has more distinct credited finishing-action/net-entry concession routes"
    if home and away:
        hz = len({target for _, target in home if target})
        az = len({target for _, target in away if target})
        if hz != az:
            return "target goalie has more distinct credited-goal concession zones"
    hv = vulnerability.get("home", {}).get("goalie_goals_conceded", 0)
    av = vulnerability.get("away", {}).get("goalie_goals_conceded", 0)
    if hv != av:
        return "target goalie has more actual credited goals conceded in the shared evidence window"
    return "target goalie has more distinct credited finishing-action/net-entry concession routes"


def _resolve_collectively_no_recency(choices, established, record):
    """Resolve by independent evidence dominance; never use dates as a tiebreak."""
    def key(player):
        return (str(player["game_id"]), str(player["player_id"]))

    profiles = defaultdict(list)
    by_id = {key(p): p for p in choices}
    for player, route, conclusion in established:
        axes = base.evidence_axes(route)
        # G2/G4's actual credited-goal-area match is an explicit, separate axis.
        alignment = route.get("goal_zone_alignment") or {}
        area = alignment.get("area")
        if area:
            axes[f"credited_goal_area_alignment:{area}"] = True
        if route.get("action"):
            axes[f"credited_finishing_action:{route['action']}"] = True
        if route["facts"].get("shooting_orientation"):
            axes["current_shooting_orientation"] = True
        if route["facts"].get("deployment"):
            axes["current_finishing_access"] = True
        if route["facts"].get("independent_recipient"):
            axes["individual_finishing_assignment"] = True
        profiles[key(player)].append(((route.get("action"), area), frozenset(axes)))
        record(9, player=list(key(player)),
               route={"unit": route.get("unit"), "action": route.get("action"),
                      "goal_area": area, "creation": route.get("creation"),
                      "origin": route.get("origin"),
                      "defensive_breakdown": route.get("breakdown")},
               corroboration=axes,
               goal_area_alignment=alignment)

    def covers(winner_routes, challenger_routes):
        return bool(winner_routes and challenger_routes) and all(
            any(challenger_axes <= winner_axes
                for _, winner_axes in winner_routes)
            for _, challenger_axes in challenger_routes
        )

    rivals = {identity: set() for identity in profiles}
    for winner in rivals:
        for challenger in rivals:
            if winner == challenger:
                continue
            a, b = profiles[winner], profiles[challenger]
            if covers(a, b) and not covers(b, a):
                rivals[challenger].add(winner)
                record(9, better_supported=list(winner), challenger=list(challenger),
                       reason="independent G2-G8 corroboration covers the challenger and adds evidence",
                       supporting_axes=sorted(set().union(*(axes for _, axes in a))),
                       challenger_axes=sorted(set().union(*(axes for _, axes in b))))

    # Matchup frontiers are diagnostic only. Unrestricted selection is slate-wide
    # and may contain more than one player from the same game.
    grouped = defaultdict(set)
    for identity in rivals:
        grouped[identity[0]].add(identity)
    for game_id, members in sorted(grouped.items()):
        frontier = sorted(pid for pid in members if not (rivals[pid] & members))
        record(9, matchup_game_id=game_id,
               matchup_frontier=[list(pid) for pid in frontier],
               matchup_survivor=list(frontier[0]) if len(frontier) == 1 else None,
               matchup_candidates=[list(pid) for pid in sorted(members)])

    remaining = set(rivals)
    selected = []
    while remaining:
        frontier = sorted(pid for pid in remaining if not (rivals[pid] & remaining))
        if not frontier or len(selected) + len(frontier) > 4:
            record(9, unresolved_boundary=[list(pid) for pid in frontier],
                   already_selected=[list(pid) for pid in selected],
                   reason="more than four incomparable recipients; no recency or arbitrary cutoff")
            return []
        winners = set(frontier)
        selected.extend(frontier)
        defeated = {pid for pid in remaining - winners if rivals[pid] & winners}
        record(9, selected_frontier=[list(pid) for pid in frontier],
               defeated_challengers=[list(pid) for pid in sorted(defeated)],
               reason="retain the undominated collective frontier; no recency, goal-volume or market tiebreak")
        remaining.difference_update(winners | defeated)
        if len(selected) >= 3:
            break
    return [by_id[pid] for pid in selected] if 3 <= len(selected) <= 4 else []


def run_sequential(ledger, roster, slate_date):
    trace = {f"G{i}": {"responsibility": name, "records": []}
             for i, name in enumerate(base.GATES)}
    missing = []
    blocking_errors = []
    pending_research = []
    gate_counts = {f"G{i}": Counter() for i in range(2, 9)}

    def record(gate, **row):
        trace[f"G{gate}"]["records"].append(row)

    def issue(gate, reason, *, blocking=True, **details):
        item = dict(gate=f"G{gate}", reason=reason, **details)
        missing.append(item)
        if blocking:
            blocking_errors.append(item)

    def decision(gate, player, status, reason, **evidence):
        identity = {"game_id": str(player["game_id"]),
                    "player_id": str(player["player_id"]),
                    "player": player.get("player")}
        gate_counts[f"G{gate}"][status] += 1
        row = dict(**identity, decision=status,
                   advanced=status == "PASS",
                   eliminated=status == "ELIMINATED",
                   pending=status == "PENDING",
                   reason=reason, **evidence)
        record(gate, **row)
        if status == "PENDING":
            pending_research.append(dict(gate=f"G{gate}", **identity, reason=reason))
            missing.append(dict(gate=f"G{gate}", **identity, reason=reason))
        return status

    as_of = base.utc_instant(ledger.get("as_of"))
    games = ledger.get("games", [])
    mode = ledger.get("mode")
    expected_games = []
    complete_game_ids = set()
    contexts = {}
    if not as_of:
        issue(0, "timestamped snapshot required")
    if mode not in ("projected", "confirmed"):
        issue(0, "mode must be explicitly projected or confirmed")
    if not games:
        issue(0, "slate schedule missing")

    if as_of:
        slate = ledger.get("slate") or {}
        expected_games = [base.eid(v) for v in slate.get("game_ids", [])]
        actual_games = [base.eid(g.get("game_id")) for g in games]
        if (slate.get("date") != slate_date or not base.receipt(slate, as_of)
                or not expected_games or "" in expected_games
                or len(set(expected_games)) != len(expected_games)
                or sorted(expected_games) != sorted(actual_games)):
            issue(0, "full scheduled slate coverage not established")

        goal_events, contradictions = base.valid_goals(ledger, as_of, slate_date)
        if contradictions:
            issue(0, "conflicting credited goal records excluded from evidence",
                  blocking=False, goal_ids=contradictions)

        ids = Counter(base.eid(g.get("game_id")) for g in games)
        roster_keys = Counter((base.eid(p.get("game_id")), base.eid(p.get("team")),
                               base.eid(p.get("player_id"))) for p in roster)

        for game in games:
            gid = base.eid(game.get("game_id"))
            cutoff = base.utc_instant(game.get("start_utc"))
            if (not gid or ids[gid] != 1 or game.get("date") != slate_date or not cutoff
                    or (not ledger.get("whole_slate") and as_of >= cutoff)
                    or not base.receipt(game, as_of)
                    or game.get("mode") != mode
                    or (mode == "confirmed" and game.get("confirmed") is not True)
                    or not game.get("home_team") or not game.get("away_team")
                    or game.get("home_team") == game.get("away_team")
                    or not game.get("home_goalie") or not game.get("away_goalie")
                    or game.get("home_goalie") == game.get("away_goalie")):
                issue(0, "unverified scheduled game evidence", game_id=gid)
                continue

            goalie_profiles = base.goalie_profiles_by_attack_side(game, goal_events)
            vulnerability = base.opponent_vulnerability_by_attack_side(game, goal_events)
            for side, other in (("home", "away"), ("away", "home")):
                goalie_id = base.eid(game.get(f"{other}_goalie"))
                edge = (ledger.get("edge_goalie_profiles") or {}).get(goalie_id)
                edge_score = _goalie_edge_score(edge, as_of)
                vulnerability.setdefault(side, {})
                vulnerability[side]["edge_goal_profile"] = edge_score
                vulnerability[side]["edge_profile_available"] = edge_score is not None

            selected_side = _select_attack_side(goalie_profiles, vulnerability)
            selection_basis = _selection_basis(vulnerability, goalie_profiles, selected_side)
            target_goalie = (game.get("away_goalie" if selected_side == "home" else "home_goalie")
                             if selected_side else None)
            goalie_only_vulnerability = {
                side: {
                    "target_goalie_id": values.get("target_goalie_id"),
                    "goalie_goals_conceded": values.get("goalie_goals_conceded"),
                    "goalie_goal_event_ids": values.get("goalie_goal_event_ids", []),
                    "edge_profile_available": values.get("edge_profile_available", False),
                    "edge_goal_profile": values.get("edge_goal_profile"),
                }
                for side, values in vulnerability.items()
            }
            record(0, game_id=gid,
                   attacking_sides=[selected_side] if selected_side else [],
                   attacking_side=selected_side, target_goalie=target_goalie,
                   selection_basis=selection_basis,
                   route_tie_is_terminal=False,
                   goalie_only_vulnerability=goalie_only_vulnerability,
                   goalie_profiles={side: sorted(profile) for side, profile in goalie_profiles.items()},
                   goal_area_source="NHL EDGE credited goalie goals-against by rink area",
                   no_team_defense_comparison_at_G0=True,
                   no_shots_or_saves_used=True)
            if selected_side is None:
                issue(0, "G0 could not establish a source-backed weaker attack side after NHL EDGE credited-goal areas and official goalie/defense concessions",
                      game_id=gid)
                continue

            other = "home" if selected_side == "away" else "away"
            team = base.eid(game[f"{selected_side}_team"])
            opponent = base.eid(game[f"{other}_team"])
            goalie = base.eid(game[f"{other}_goalie"])
            expected = [base.eid(x) for x in game.get(f"{selected_side}_skater_ids", [])]
            roster_for_side = [p for p in roster
                               if base.eid(p.get("game_id")) == gid
                               and base.eid(p.get("team")) == team]
            roster_ids = {base.eid(p.get("player_id")) for p in roster_for_side}
            verified_roster = [
                p for p in roster_for_side
                if base.eid(p.get("player_id")) and p.get("player")
                and p.get("mode") == mode
                and (mode != "confirmed" or p.get("confirmed") is True)
                and base.receipt(p, as_of)
                and base.eid(p.get("goalie")) == goalie
                and roster_keys[(gid, team, base.eid(p["player_id"]))] == 1
            ]
            observed = {base.eid(p["player_id"]) for p in verified_roster}
            complete = bool(expected) and len(set(expected)) == len(expected) and (
                set(expected) == observed == roster_ids)
            record(1, game_id=gid, team=team, eligible_player_ids=sorted(observed),
                   complete=complete, attacking_side=selected_side, target_goalie=goalie)
            if not complete:
                issue(1, "eligible skater census mismatch; G1 selected-side pool is incomplete",
                      game_id=gid, expected=sorted(set(expected)), observed=sorted(observed))

            eligible = [dict(p, game_id=gid, team=team, player_id=base.eid(p["player_id"]))
                        for p in verified_roster if base.eid(p["player_id"]) in set(expected)]
            filtered = dict(
                ledger,
                opportunities=[a for a in ledger.get("opportunities", [])
                               if base.eid(a.get("game_id")) == gid
                               and base.eid(a.get("team")) == team
                               and a.get("mode") == mode
                               and base.utc_instant(a.get("start_utc")) == cutoff],
                deployments=[a for a in ledger.get("deployments", [])
                             if a.get("mode") == mode],
            )
            contexts[gid] = {
                "game": game, "team": team, "opponent": opponent, "goalie": goalie,
                "eligible": eligible, "complete": complete, "cutoff": cutoff,
                "projections": base.current_routes(filtered, eligible, slate_date),
                "conceded": [e for e in goal_events if base.eid(e.get("goalieId")) == goalie],
                "defense": [e for e in goal_events if base.eid(e.get("againstTeamId")) == opponent],
            }
            if complete:
                complete_game_ids.add(gid)

    # G2: identify the player's own credited-goal archetype from NHL EDGE goals by area.
    g2_players = []
    for gid, ctx in contexts.items():
        for player in ctx["eligible"]:
            pid = player["player_id"]
            profile = (ledger.get("edge_skater_profiles") or {}).get(pid)
            zones = _edge_zone_map(profile, "skater", as_of)
            if zones is None:
                status = decision(2, player, "PENDING",
                                  "NHL EDGE credited skater-goal area profile is missing or not timestamp-valid",
                                  source=(profile or {}).get("source"))
                continue
            goal_zones = {area: count for area, count in zones.items() if count > 0}
            total = sum(zones.values())
            if total == 0:
                decision(2, player, "ELIMINATED",
                         "complete NHL EDGE season profile records zero credited goals; no observed shooter archetype",
                         goal_zones=goal_zones, total_credited_goals=0,
                         source=profile["source"])
                continue
            decision(2, player, "PASS",
                     "player has a source-backed credited-goal archetype",
                     goal_zones=goal_zones, total_credited_goals=total,
                     source=profile["source"], published_at=profile["published_at"])
            g2_players.append((gid, player, zones))

    # G3: the player's independently sourced hand must match a hand on a goal
    # actually conceded by tonight's G0 target goalie. No self-comparison.
    g3_players = []
    for gid, player, skater_zones in g2_players:
        ctx = contexts[gid]
        pid = player["player_id"]
        hand_source = player.get("shoots_source") or player.get("source")
        hand_at = player.get("shoots_published_at") or player.get("published_at")
        raw_hand = str(player.get("shoots") or "").strip().lower()
        hand = {"l": "left", "r": "right"}.get(raw_hand, raw_hand)
        if (hand not in {"left", "right"}
                or not base.receipt({"source": hand_source, "published_at": hand_at}, as_of)):
            decision(3, player, "PENDING", "candidate shooting hand lacks an independent dated NHL identity receipt")
            continue
        goalie_hands = [ _goal_hand(event, as_of) for event in ctx["conceded"] ]
        known_hands = {value for value in goalie_hands if value}
        complete_hand_sample = bool(ctx["conceded"]) and all(value for value in goalie_hands)
        if not complete_hand_sample:
            decision(3, player, "PENDING",
                     "target-goalie credited-goal handedness sample is incomplete",
                     candidate_hand=hand, target_goalie_known_hands=sorted(known_hands),
                     target_goalie_goal_count=len(ctx["conceded"]))
            continue
        if hand not in known_hands:
            decision(3, player, "ELIMINATED",
                     "candidate hand does not match either handedness on the target goalie's complete credited-goal concession sample",
                     candidate_hand=hand, target_goalie_known_hands=sorted(known_hands),
                     target_goalie=ctx["goalie"])
            continue
        decision(3, player, "PASS",
                 "candidate hand matches a shooter hand on an actual goal conceded by the target goalie",
                 candidate_hand=hand, target_goalie_known_hands=sorted(known_hands),
                 target_goalie=ctx["goalie"], source=hand_source, published_at=hand_at)
        g3_players.append((gid, player, skater_zones, hand))

    # G4: match the skater's actual credited-goal areas to this target goalie's
    # actual credited goals-against areas. Different historical goalies are expected.
    g4_players = []
    for gid, player, skater_zones, hand in g3_players:
        ctx = contexts[gid]
        pid = player["player_id"]
        skater_profile = (ledger.get("edge_skater_profiles") or {}).get(pid)
        goalie_profile = (ledger.get("edge_goalie_profiles") or {}).get(ctx["goalie"])
        skater_map = _edge_zone_map(skater_profile, "skater", as_of)
        goalie_map = _edge_zone_map(goalie_profile, "goalie", as_of)
        if skater_map is None or goalie_map is None:
            decision(4, player, "PENDING",
                     "G4 requires both a valid skater credited-goal map and the selected goalie's credited-goals-against map",
                     skater_profile_found=skater_map is not None,
                     goalie_profile_found=goalie_map is not None)
            continue
        aligned = sorted(area for area, goals in skater_map.items()
                         if goals > 0 and goalie_map.get(area, 0) > 0)
        if not aligned:
            decision(4, player, "ELIMINATED",
                     "player's observed credited-goal areas do not intersect the target goalie's observed credited-goals-against areas",
                     skater_goal_zones={k:v for k,v in skater_map.items() if v > 0},
                     goalie_conceded_goal_zones={k:v for k,v in goalie_map.items() if v > 0},
                     target_goalie=ctx["goalie"])
            continue
        decision(4, player, "PASS",
                 "player has at least one actual credited-goal area also present in the target goalie's credited-goals-against profile",
                 aligned_goal_zones=aligned,
                 skater_goal_zones={k:v for k,v in skater_map.items() if v > 0},
                 goalie_conceded_goal_zones={k:v for k,v in goalie_map.items() if v > 0},
                 skater_source=skater_profile["source"], goalie_source=goalie_profile["source"],
                 no_same_goalie_history_required=True, no_shots_or_attempts_used=True)
        g4_players.append((gid, player, skater_map, goalie_map, hand, aligned))

    # G5: current RotoWire EV/PP deployment access. A complete, dated advanced
    # lineup with no unit is a real no-access result; an unavailable source is pending.
    g5_players = []
    for gid, player, skater_map, goalie_map, hand, aligned in g4_players:
        units = player.get("projected_units") or (
            [player.get("projected_unit")] if player.get("projected_unit") else [])
        unit_sources = player.get("unit_source_by_unit") or {}
        unit_times = player.get("unit_published_at_by_unit") or {}
        valid_units = []
        for unit in units:
            source = unit_sources.get(unit) or player.get("unit_source") or player.get("source")
            stamp = unit_times.get(unit) or player.get("unit_published_at") or player.get("published_at")
            if base.receipt({"source": source, "published_at": stamp}, as_of):
                valid_units.append({"unit": unit, "source": source, "published_at": stamp})
        dep_source = player.get("deployment_source")
        dep_at = player.get("deployment_source_published_at")
        dep_complete = player.get("deployment_source_complete") is True
        complete_receipt = base.receipt({"source": dep_source, "published_at": dep_at}, as_of)
        if valid_units:
            decision(5, player, "PASS",
                     "dated RotoWire assignment gives the player current EV or PP access",
                     current_units=valid_units)
            g5_players.append((gid, player, skater_map, goalie_map, hand, aligned, valid_units))
        elif dep_complete and complete_receipt:
            decision(5, player, "ELIMINATED",
                     "complete dated RotoWire deployment source lists no current EV or PP assignment",
                     deployment_source=dep_source, deployment_published_at=dep_at)
        else:
            decision(5, player, "PENDING",
                     "current deployment source is incomplete; absence of a unit is not treated as a scratch",
                     deployment_source=dep_source, deployment_published_at=dep_at)

    # Build the dated credited-goal route chain once; later gates only see G5 passers.
    recent_cutoff = Date.fromisoformat(slate_date) - timedelta(days=14)
    g6_players = []
    for gid, player, skater_map, goalie_map, hand, aligned, valid_units in g5_players:
        ctx = contexts[gid]
        pid = player["player_id"]
        own = [e for e in goal_events if base.eid(e.get("shooterId")) == pid]
        recent_own = [e for e in own
                      if isinstance(e.get("date"), str) and e["date"] >= recent_cutoff.isoformat()]
        plays = ctx["projections"].get((gid, ctx["team"], pid), [])
        if not plays:
            decision(6, player, "PENDING",
                     "no dated current-unit credited-finisher route is available for defensive-interaction comparison",
                     own_credited_goals=len(own), recent_credited_goals=len(recent_own))
            continue
        route_entries = []
        for route in plays:
            play = route["play"]
            action = _event_action(play)
            own_fit = [e for e in own if action and _event_action(e) == action]
            goalie_fit = [e for e in ctx["conceded"] if action and _event_action(e) == action]
            origin = base.route_value(play, "opportunity_origin")
            breakdown = base.route_value(play, "defensive_breakdown")
            defense_fit = [
                e for e in ctx["defense"]
                if origin and base.route_value(e, "opportunityOrigin") == origin
                and base.route_value(e, "defensiveBreakdown")
                and (not breakdown or base.route_value(e, "defensiveBreakdown") == breakdown)
            ]
            opponent_breakdowns = sorted({base.route_value(e, "defensiveBreakdown")
                                          for e in defense_fit})
            setup = route["setup_player_ids"]
            setup_ids = {base.eid(x) for x in setup}
            goal_ref = play.get("historical_goal_reference") or {}
            goal_ref_key = (base.eid(goal_ref.get("gameId")), base.eid(goal_ref.get("eventId")))

            def setup_credited_on_finish(event):
                assists = {base.eid(event.get("assist1PlayerId")),
                           base.eid(event.get("assist2PlayerId"))}
                same_event = not all(goal_ref_key) or base.goal_id(event) == goal_ref_key
                return bool(setup_ids & assists) and same_event

            creation = base.route_value(play, "creation")
            creation_fit = [
                e for e in own
                if (creation and base.route_value(e, "delivery") == creation)
                or setup_credited_on_finish(e)
            ]
            setup_supported = bool(setup) if play.get("setup_role") else (
                creation in {"self_created", "self_recovery", "own_rebound"})
            puck_creation = bool(creation_fit and setup_supported)
            for area in aligned:
                area_alignment = {
                    "area": area,
                    "skater_credited_goals_from_area": skater_map.get(area, 0),
                    "target_goalie_credited_goals_against_from_area": goalie_map.get(area, 0),
                    "skater_source": (ledger.get("edge_skater_profiles") or {}).get(pid, {}).get("source"),
                    "goalie_source": (ledger.get("edge_goalie_profiles") or {}).get(ctx["goalie"], {}).get("source"),
                    "same_historical_goalie_required": False,
                    "shot_attempts_used": False,
                }
                facts = {
                    "finisher_history": bool(own_fit),
                    "goalie_concession": bool(goalie_fit),
                    "shooting_orientation": True,
                    "defense": bool(defense_fit),
                    "puck_creation": puck_creation,
                    "deployment": bool(valid_units),
                    "independent_recipient": (
                        route["status"] in {"recipient_identified", "shared_finishing_role", "projected_candidate"}
                        and pid in {base.eid(x) for x in route["finishing_player_ids"]}
                    ),
                }
                route_entries.append(dict(
                    action=action, target=area, goal_zone=area,
                    goal_zone_alignment=area_alignment,
                    creation=creation, origin=origin, breakdown=breakdown,
                    opponent_breakdowns=opponent_breakdowns, facts=facts,
                    status=route["status"], unit=play["unit"], source=play["source"],
                    setup_status=route["setup_status"], setup_player_ids=setup,
                    finishing_player_ids=route["finishing_player_ids"],
                    scorer_goals=own_fit, goalie_goals=goalie_fit,
                    defense_goals=defense_fit, creation_goals=creation_fit,
                    historical_goal_reference=play.get("historical_goal_reference"),
                    recent_scorer_goal_count=len([
                        e for e in recent_own if not action or _event_action(e) == action
                    ]),
                    setup_role=play.get("setup_role"),
                ))

        defense_routes = [r for r in route_entries if r["facts"]["defense"]]
        if not defense_routes:
            decision(6, player, "PENDING",
                     "no independently documented opponent defensive breakdown matches the player's credited-goal origin and route",
                     route_count=len(route_entries),
                     documented_opponent_breakdowns=sorted({
                         str(base.route_value(e, "defensiveBreakdown"))
                         for e in ctx["defense"] if base.route_value(e, "defensiveBreakdown")
                     }))
            continue
        decision(6, player, "PASS",
                 "opponent has an actual credited-goal defensive breakdown on the candidate's scoring origin",
                 routes_entering=len(route_entries), routes_advanced=len(defense_routes),
                 route_evidence=[{
                     "action": r["action"], "goal_zone": r["goal_zone"],
                     "origin": r["origin"], "breakdown": r["breakdown"],
                     "defensive_goal_ids": [list(base.goal_id(e)) for e in r["defense_goals"]],
                 } for r in defense_routes])
        g6_players.append((gid, player, skater_map, goalie_map, hand, aligned, valid_units,
                           defense_routes, own, recent_own))

    # G7: trace the credited setup-to-finisher chain on the current projected unit.
    g7_players = []
    for gid, player, skater_map, goalie_map, hand, aligned, valid_units, routes, own, recent_own in g6_players:
        passing_routes = [r for r in routes if r["facts"]["puck_creation"]]
        if not passing_routes:
            decision(7, player, "PENDING",
                     "current-unit setup-to-finisher credit or a documented self-created/rebound route is not established",
                     routes_entering=len(routes),
                     setup_statuses=sorted({str(r["setup_status"]) for r in routes}))
            continue
        decision(7, player, "PASS",
                 "credited assist chain from a current setup teammate, or a documented self-created/rebound route, reaches the finisher",
                 routes_entering=len(routes), routes_advanced=len(passing_routes),
                 setup_player_ids=sorted({str(x) for r in passing_routes for x in r["setup_player_ids"]}))
        g7_players.append((gid, player, skater_map, goalie_map, hand, aligned, valid_units,
                           passing_routes, own, recent_own))

    # G8: distinguish the credited finisher from setup/assist-only players and
    # require a recent credited goal to confirm current finishing ownership.
    contenders = []
    for gid, player, skater_map, goalie_map, hand, aligned, valid_units, routes, own, recent_own in g7_players:
        pid = player["player_id"]
        passing_routes = []
        explicit_nonfinisher = []
        for route in routes:
            ownership = (
                route["status"] in {"recipient_identified", "shared_finishing_role", "projected_candidate"}
                and pid in {base.eid(x) for x in route["finishing_player_ids"]}
            )
            recent_matching = [
                e for e in recent_own
                if not route.get("action") or _event_action(e) == route["action"]
            ]
            if ownership and recent_matching:
                passing_routes.append(route)
            elif not ownership:
                explicit_nonfinisher.append(route)
        if passing_routes:
            decision(8, player, "PASS",
                     "official credited-goal scorer identity and recent goal evidence confirm finishing ownership; assist-only status is not substituted",
                     routes_entering=len(routes), routes_advanced=len(passing_routes),
                     recent_credited_goals=len(recent_own),
                     credited_scorer_goal_ids=[list(base.goal_id(e)) for e in recent_own])
            contenders.append(dict(
                player, routes=passing_routes, opponent=contexts[gid]["opponent"],
                start_utc=contexts[gid]["game"]["start_utc"],
                pool_complete=contexts[gid]["complete"],
                confirmed=mode == "confirmed" and player.get("confirmed") is True,
                gate_status="G0-G8_PASS",
            ))
        elif explicit_nonfinisher:
            decision(8, player, "ELIMINATED",
                     "current route identifies the player as setup/assist-only, not the credited finisher",
                     routes_entering=len(routes), recent_credited_goals=len(recent_own))
        else:
            decision(8, player, "PENDING",
                     "no recent credited goal confirms the current projected finisher role",
                     routes_entering=len(routes), recent_credited_goals=len(recent_own))

    # G9: collective slate-wide comparison of only G0-G8 passers.
    choices_by_identity = {}
    candidate_routes = []
    collective_profiles = []
    for player in contenders:
        identity = (str(player["game_id"]), str(player["player_id"]))
        route_rows = []
        for route in player["routes"]:
            conclusion = {
                "action": route["action"],
                "goal_area": route["goal_zone"],
                "goal_area_alignment": route["goal_zone_alignment"],
                "current_role_status": route["status"],
                "gate_contributions": {
                    "G2_shooter_archetype": "PASS",
                    "G3_handedness": "PASS",
                    "G4_finishing_mechanism": "PASS",
                    "G5_deployment": "PASS",
                    "G6_defensive_interaction": "PASS",
                    "G7_puck_creation": "PASS",
                    "G8_finishing_ownership": "PASS",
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
                "developed_for_collective_comparison": True,
            }
            route_rows.append(conclusion)
            choices_by_identity[identity] = player
            candidate_routes.append((player, route, conclusion))
        collective_profiles.append({
            "game_id": player["game_id"], "player_id": player["player_id"],
            "player": player["player"], "pool_complete": player.get("pool_complete") is True,
            "routes": route_rows, "cumulative_conclusion": "G0_G8_PASS",
        })

    choices = list(choices_by_identity.values())
    duplicate_players = len({str(p["player_id"]) for p in choices}) != len(choices)
    if duplicate_players:
        issue(9, "same stable player identity appears in multiple games")
    comparison_records = []
    def compare_record(_gate, **row):
        comparison_records.append(row)

    full_slate = bool(expected_games) and set(expected_games) == complete_game_ids
    full_slate = full_slate and not any(x["gate"] in ("G0", "G1") for x in blocking_errors)
    selected = (_resolve_collectively_no_recency(choices, candidate_routes, compare_record)
                if choices else [])
    matchup_survivors = [r["matchup_survivor"] for r in comparison_records
                         if r.get("matchup_survivor")]
    collective_frontier = [pid for r in comparison_records
                           for pid in r.get("selected_frontier", [])]
    resolved = 3 <= len(selected) <= 4 and not duplicate_players

    # Summary is deliberately the first G9 record; publication and dashboard
    # consumers bind to this exact decision set.
    record(9, evaluated=[[p["game_id"], p["player_id"]] for p in contenders],
           complete_pool_games=sorted(complete_game_ids), full_slate_coverage=full_slate,
           candidate_profiles=collective_profiles,
           supported=[[p["game_id"], p["player_id"]] for p in choices],
           matchup_survivors=matchup_survivors,
           collective_frontier=collective_frontier,
           selected=[[p["game_id"], p["player_id"]] for p in selected] if resolved else [],
           resolved=resolved,
           selection_policy="G0-G8 sequential passers; collective independent-evidence dominance; no recency, shot-volume, odds, arbitrary rank or game quota")
    trace["G9"]["records"].extend(comparison_records)

    if len(choices) < 3:
        issue(9, "G0-G8 sequential survivors currently identify fewer than three distinct recipients",
              candidate_count=len(choices), pending_gate_count=len(pending_research))
    elif not selected:
        issue(9, "collective evidence remains incomparable at the Core cutoff; no arbitrary cutoff applied",
              candidate_count=len(choices), survivor_count=len(collective_frontier))
    core = selected if resolved else []
    record(10, player_ids=[p["player_id"] for p in core], assembled=bool(core),
           exact_G9_decisions_preserved=True)

    progression = {}
    for gate in range(2, 9):
        counts = gate_counts[f"G{gate}"]
        progression[f"G{gate}"] = {
            "entered": sum(counts.values()),
            "advanced": counts["PASS"],
            "eliminated": counts["ELIMINATED"],
            "pending": counts["PENDING"],
        }
    progression["G0"] = {
        "entered": len(trace["G0"]["records"]),
        "advanced": sum(bool(r.get("attacking_side")) for r in trace["G0"]["records"]),
        "eliminated": 0, "pending": sum(not bool(r.get("attacking_side")) for r in trace["G0"]["records"]),
    }
    progression["G1"] = {
        "entered": len(trace["G1"]["records"]),
        "advanced": sum(bool(r.get("complete")) for r in trace["G1"]["records"]),
        "eliminated": 0, "pending": sum(not bool(r.get("complete")) for r in trace["G1"]["records"]),
    }

    return {
        "date": slate_date, "slate_date": slate_date, "as_of": ledger.get("as_of"),
        "stage": mode, "mode": mode, "core": core,
        "matchup_survivors": matchup_survivors,
        "collective_frontier": collective_frontier,
        "evaluation_window": "whole_slate" if ledger.get("whole_slate") else "pregame",
        "pregame": bool(as_of and games and all(
            base.utc_instant(x.get("start_utc")) and as_of < base.utc_instant(x["start_utc"])
            for x in games)),
        "games": [{"game_id": base.eid(g.get("game_id")), "start_utc": g.get("start_utc"),
                   "confirmed": mode == "confirmed" and g.get("confirmed") is True}
                  for g in games],
        "gate_trace": trace, "gate_progression": progression,
        "pending_research": pending_research,
        "missing_evidence": missing, "blocking_errors": blocking_errors,
        "evaluated": contenders,
        "selection_status": "assembled" if core else "unresolved",
        "certified": bool(core) and not blocking_errors and not pending_research,
        "certification_scope": "source-backed projected/confirmed input snapshot; G0-G8 sequential execution",
        "engine": "unrestricted-g0-g10",
    }
