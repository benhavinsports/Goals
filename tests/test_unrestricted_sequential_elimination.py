import unittest

from unrestricted.run_g0_g10 import (
    run, resolve_collectively, scorer_goal_zone_alignment, evidence_axes,
    g9_goal_zone_profile, g9_select_core,
)
from unrestricted.run_from_nhl import (
    derive_projected_route_inputs, attach_scouting_fallback_profiles,
)
from unrestricted.g2_archetype import classify as classify_g2
from unrestricted.unrestricted_blender import goal_zone


DAY = "2026-12-08"
AS_OF = "2026-12-08T12:00:00Z"
START = "2026-12-08T23:00:00Z"
NHL = "https://api-web.nhle.com/v1/gamecenter/fixture/play-by-play"
ROTOWIRE = "https://www.rotowire.com/hockey/nhl-lineups.php"
BIOS = "https://api.nhle.com/stats/rest/en/skater/bios?fixture"
RECAP = "https://www.nhl.com/news/fixture-game-recap-2026-12-08"


def goal(game_id, event_id, scorer, goalie, *, action, target, hand="left",
         against=None, origin=None, breakdown=None, delivery=None,
         assist=None, date="2026-12-07"):
    row = {
        "type": "goal", "credited": True, "emptyNet": False,
        "date": date, "gameId": str(game_id), "eventId": str(event_id),
        "shooterId": str(scorer), "goalieId": str(goalie),
        "finishingAction": action, "goalieTarget": target,
        "source": NHL, "published_at": AS_OF,
        "shooterHandedness": hand,
        "shooterHandednessSource": BIOS,
        "shooterHandednessPublishedAt": AS_OF,
    }
    if against:
        row["againstTeamId"] = against
    if origin:
        row["opportunityOrigin"] = origin
    if breakdown:
        row["defensiveBreakdown"] = breakdown
    if delivery:
        row["delivery"] = delivery
    if assist:
        row["assist1PlayerId"] = assist
    return row


def fixture():
    players = [f"p{i}" for i in range(7)]
    games = [{
        "game_id": "1", "date": DAY, "start_utc": START,
        "home_team": "HOME", "away_team": "AWAY",
        "home_goalie": "HG", "away_goalie": "AG",
        "home_skater_ids": players, "away_skater_ids": ["away1"],
        "mode": "projected", "confirmed": False,
        "source": "https://www.nhl.com/schedule",
        "published_at": AS_OF,
    }]
    roster = [{
        "game_id": "1", "team": "HOME", "player_id": pid, "player": f"Player {pid}",
        "goalie": "AG", "shoots": "R" if pid == "p1" else "L",
        "shoots_source": BIOS, "shoots_published_at": AS_OF,
        "mode": "projected", "confirmed": False,
        "source": ROTOWIRE, "published_at": AS_OF,
        "projected_units": ["EV:F1"], "projected_unit": "EV:F1",
        "unit_source": ROTOWIRE, "unit_published_at": AS_OF,
        "unit_source_by_unit": {"EV:F1": ROTOWIRE},
        "unit_published_at_by_unit": {"EV:F1": AS_OF},
    } for pid in players]
    roster.append({
        "game_id": "1", "team": "AWAY", "player_id": "away1", "player": "Away player",
        "goalie": "HG", "shoots": "R", "shoots_source": BIOS,
        "shoots_published_at": AS_OF, "mode": "projected", "confirmed": False,
        "source": ROTOWIRE, "published_at": AS_OF,
        "projected_units": ["EV:F1"], "projected_unit": "EV:F1",
        "unit_source": ROTOWIRE, "unit_published_at": AS_OF,
    })

    events = [
        # The target goalie AG conceded two goals on the same put-back route.
        goal("goalie-ag", 1, "opponent1", "AG", action="put_back", target="low_glove"),
        goal("goalie-ag", 2, "opponent2", "AG", action="put_back", target="low_glove"),
        goal("team-defense", 1, "unrelated-finisher", "BACKUP", action="put_back",
             target="high_blocker", against="AWAY"),
        goal("goalie-ag", 3, "opponent5", "AG", action="put_back", target="low_glove"),
        # The other goalie conceded only one goal, so G0 must select HOME.
        goal("goalie-hg", 1, "opponent3", "HG", action="one_timer", target="high_blocker",
             against="HOME", origin="rush", breakdown="missed_clear"),
    ]

    for i, pid in enumerate(players):
        action = "wrist" if pid == "p2" else "put_back"
        delivery = "own_rebound"
        own = goal(f"own-{pid}", 100+i, pid, "UNRELATED_GOALIE",
                   action=action, target="five_hole", delivery=delivery,
                   assist="p6" if pid == "p0" else None)
        events.append(own)

    opportunities = []
    deployments = []
    for i, pid in enumerate(players):
        # p3 has no current deployment receipt and is eliminated at G5.
        if pid != "p3":
            role = "setup" if pid == "p6" else "finisher"
            deployments.append({
                "game_id": "1", "team": "HOME", "unit": "EV:F1",
                "player_id": pid, "role": role, "date": DAY, "mode": "projected",
                "confirmed": False, "source": ROTOWIRE, "published_at": AS_OF,
            })
        if pid == "p6":
            continue
        origin = "rush" if pid == "p4" else "recovery"
        creation = "pass" if pid == "p5" else "own_rebound"
        setup_role = "setup" if pid == "p0" else None
        setup_ids = ["p6"] if pid == "p0" else []
        opportunities.append({
            "game_id": "1", "team": "HOME", "unit": "EV:F1",
            "start_utc": START, "date": DAY, "mode": "projected", "confirmed": False,
            "finishing_role": "finisher", "setup_role": setup_role,
            "action": "put_back", "goalie_target": "low_glove",
            "creation": creation, "opportunity_origin": origin,
            "defensive_breakdown": "lost_mark",
            "source": RECAP, "published_at": AS_OF,
            "setup_player_ids": setup_ids,
            "historical_goal_reference": {
                "gameId": f"own-{pid}", "eventId": str(100+i), "scorerId": pid,
            },
            "role_projection_method": "HISTORICAL_CREDITED_GOAL_CHAIN_JOINED_TO_DATED_PROJECTED_LINE_UNIT",
        })

    ledger = {
        "date": DAY, "mode": "projected", "as_of": AS_OF, "whole_slate": False,
        "slate": {"date": DAY, "game_ids": ["1"], "source": "https://www.nhl.com/schedule",
                  "published_at": AS_OF},
        "games": games, "historicalOfficialPbpEvents": events,
        "opportunities": opportunities, "deployments": deployments,
    }
    return ledger, roster


class SequentialEliminationTests(unittest.TestCase):
    def test_minority_hand_passes_and_cannot_borrow_opposite_hand_weakness(self):
        ledger, roster = fixture()
        ledger["historicalOfficialPbpEvents"].append(
            goal("goalie-ag", 4, "right-finisher", "AG", hand="right",
                 action="put_back", target="high_glove"))
        out = run(ledger, roster, DAY)
        row3, = [r for r in out["gate_trace"]["G3"]["records"] if r["player_id"] == "p1"]
        self.assertEqual(row3["target_goalie_credited_goals_by_hand"], {"left": 3, "right": 1})
        self.assertEqual(row3["decision"], "PASS")
        row4, = [r for r in out["gate_trace"]["G4"]["records"] if r["player_id"] == "p1"]
        self.assertEqual([r["target"] for r in row4["aligned_mechanisms"]], ["high_glove"])
        row5, = [r for r in out["gate_trace"]["G5"]["records"] if r["player_id"] == "p1"]
        self.assertEqual(row5["current_access"][0]["target"], "high_glove")

    def test_g5_keeps_documented_action_with_current_unit_not_old_goal_date_or_target(self):
        ledger, roster = fixture()
        event = next(g for g in ledger["historicalOfficialPbpEvents"] if g["shooterId"] == "p0")
        event["date"] = "2026-11-01"
        ledger["opportunities"], ledger["deployments"] = derive_projected_route_inputs(ledger, roster)
        out = run(ledger, roster, DAY)
        row, = [r for r in out["gate_trace"]["G5"]["records"] if r["player_id"] == "p0"]
        self.assertEqual(row["decision"], "PASS")
        self.assertEqual(row["current_access"][0]["historical_net_entry_target"], "five_hole")
        self.assertEqual(row["current_access"][0]["target"], "low_glove")

    def test_g9_keeps_four_equally_aligned_recipients_when_dates_change(self):
        players = [{"game_id": str(i), "player_id": str(i)} for i in range(4)]
        def decisions(days):
            established = []
            for i, player in enumerate(players):
                witness = {"gameId": str(i), "eventId": "1", "date": days[i],
                           "goalZone": "inner_slot"}
                route = dict(action="wrist", target="low_glove", unit="EV:F1",
                             creation="", origin="", setup_player_ids=[], defense_goals=[],
                             scorer_goals=[witness], goalie_goals=[witness],
                             facts=dict(shooting_orientation=True, deployment=True,
                                        independent_recipient=False))
                conclusion = dict(scorer_owned_goal_events=[[str(i), "1"]],
                                  goalie_concession_events=[[str(i), "1"]])
                established.append((player, route, conclusion))
            return [p["player_id"] for p in resolve_collectively(
                players, established, lambda *a, **kw: None, whole_slate=True)]
        dates = ["2026-11-01", "2026-12-03", "2026-12-04", "2026-12-05"]
        self.assertEqual(decisions(dates), ["0", "1", "2", "3"])
        self.assertEqual(decisions(dates[::-1]), decisions(dates))

    # G9 zone checks are based on credited scorer/goalie goals, never shots.
    def test_g9_zone_profile_selects_three_when_fourth_is_tied(self):
        profiles = {
            ("g1", "stamkos"): {"aligned": True, "selection_key": [3, -1, 4]},
            ("g2", "connor"): {"aligned": True, "selection_key": [2, -1, 2]},
            ("g3", "bennett"): {"aligned": True, "selection_key": [2, -3, 3]},
            ("g4", "matthew"): {"aligned": True, "selection_key": [2, -3, 2]},
            ("g5", "mckenna"): {"aligned": True, "selection_key": [2, -3, 2]},
            ("g6", "matthews"): {"aligned": True, "selection_key": [2, -3, 2]},
            ("g7", "thompson"): {"aligned": True, "selection_key": [2, -3, 2]},
        }
        selected, ranked, boundary = g9_select_core(profiles)
        self.assertEqual(selected, [("g1", "stamkos"), ("g2", "connor"), ("g3", "bennett")])
        self.assertEqual(len(ranked), 7)
        self.assertEqual(set(boundary), {
            ("g4", "matthew"), ("g5", "mckenna"),
            ("g6", "matthews"), ("g7", "thompson"),
        })

    def test_g9_does_not_break_a_tie_larger_than_four(self):
        profiles = {
            (f"g{i}", f"p{i}"): {"aligned": True, "selection_key": [2, -1, 2]}
            for i in range(5)
        }
        selected, ranked, boundary = g9_select_core(profiles)
        self.assertEqual(selected, [])
        self.assertEqual(len(boundary), 5)

    def test_g2_reuses_saved_permanent_shooter_profile_before_research(self):
        event = {
            "gameId": "old-game", "eventId": "goal-1", "date": "2026-12-07",
            "shooterId": "p1", "goalieId": "old-goalie",
            "finishingAction": "wrist", "source": NHL, "published_at": AS_OF,
            "shooterArchetype": "interior_finisher",
            "shooterArchetypeSource": RECAP,
        }
        permanent = {
            "profile_origin": "PERMANENT_PLAYER_LEDGER",
            "derived_scoring_archetype": {"statistical_archetype": "interior_or_slot_danger_scorer"},
            "documented_archetype_labels": ["interior_finisher"],
            "observed_finishing_actions": {"wrist": 1},
            "goal_events": [event],
        }
        scouting = {
            "goals": [event],
            "finishing_actions": {"wrist": 1},
            "edge": {
                "source": "https://edge.nhl.com/skaters",
                "published_at": AS_OF,
                "areas": {"high_slot": {"goals": 2, "source": "https://edge.nhl.com/skaters",
                                        "published_at": AS_OF}},
            },
        }
        result = classify_g2([], "high_slot", None, {}, permanent, scouting)
        self.assertEqual(result["decision"], "PASS")
        self.assertTrue(result["permanent_profile_consumed"])
        self.assertTrue(result["scouting_profile_reused"])
        self.assertEqual(result["permanent_derived_scoring_archetype"]["statistical_archetype"],
                         "interior_or_slot_danger_scorer")
        self.assertEqual(result["decision_basis"].split(";")[0],
                         "saved NHL EDGE skater goal-origin profile matched to G0 lane")

    def test_g1_attaches_existing_scouting_profile_for_missing_roster_identity(self):
        permanent = {"skaters": {}, "goalies": {}, "coverage": {}}
        scouting = {
            "skaters": {
                "p1": {
                    "name": "Player One", "team": "HOME", "position": "D",
                    "position_group": "defense", "position_source": BIOS,
                    "position_published_at": AS_OF,
                    "hands": [{"hand": "L", "source": BIOS, "published_at": AS_OF}],
                    "goals": [{"gameId": "g", "eventId": "1", "source": NHL,
                               "published_at": AS_OF, "officialShotType": "wrist"}],
                    "documented_archetypes": {"point_shooter": []},
                    "finishing_actions": {"wrist": 1},
                    "edge": {"areas": {"high_slot": {"goals": 1}}},
                }
            }
        }
        coverage = attach_scouting_fallback_profiles(
            permanent, scouting,
            [{"player_id": "p1", "player": "Player One", "team": "HOME",
              "position": "D", "position_source": BIOS}],
        )
        profile = permanent["skaters"]["p1"]
        self.assertEqual(coverage["attached_count"], 1)
        self.assertEqual(profile["position_group"], "defense")
        self.assertEqual(profile["shooting_hand"], "L")
        self.assertEqual(profile["profile_origin"], "SCOUTING_LEDGER_FALLBACK")
        self.assertEqual(profile["observed_finishing_actions"], {"wrist": 1})

    def test_goal_zone_reads_pbp_shot_origin_xy(self):
        self.assertEqual(goal_zone({"shot_origin_xy": [87, 2]}), "crease")
        self.assertEqual(goal_zone({"shot_origin_xy": [70, 10]}), "inner_slot")
        self.assertEqual(goal_zone({"shot_origin_xy": [50, 20]}), "outer_slot")
        self.assertEqual(goal_zone({"x": 30, "y": 0}), "high")

    def test_g9_matches_scorer_and_goalie_goal_zones_without_creation_origin(self):
        players = [{"game_id": str(i), "player_id": str(i)} for i in range(3)]
        established = []
        for i, player in enumerate(players):
            own = {
                "gameId": f"own-{i}", "eventId": "own-goal",
                "goalieId": "unrelated-goalie", "goalieTarget": "five_hole",
                "finishingAction": "wrist", "shot_origin_xy": [70, 10],
            }
            conceded = {
                "gameId": f"against-{i}", "eventId": "goal-against",
                "goalieId": f"target-goalie-{i}", "goalieTarget": "low_glove",
                "finishingAction": "wrist", "shot_origin_xy": [72, -12],
            }
            route = dict(
                action="wrist", target="low_glove", unit="EV:F1",
                creation="", origin="", setup_player_ids=[], defense_goals=[],
                creation_goals=[], scorer_goals=[own], goalie_goals=[conceded],
                facts=dict(shooting_orientation=True, deployment=True,
                           independent_recipient=False),
            )
            conclusion = dict(
                scorer_owned_goal_events=[[own["gameId"], own["eventId"]]],
                goalie_concession_events=[[conceded["gameId"], conceded["eventId"]]],
            )
            established.append((player, route, conclusion))

        records = []
        selected = resolve_collectively(
            players, established, lambda gate, **row: records.append(row),
            whole_slate=True,
        )
        self.assertEqual([p["player_id"] for p in selected], ["0", "1", "2"])
        eligible = [r for r in records if r.get("core_eligible")]
        self.assertEqual(len(eligible), 3)
        self.assertTrue(all(r["goal_zone_alignment"]["status"] == "ALIGNED"
                            for r in eligible))
        self.assertTrue(all(r["goal_zone_alignment"]["matched_goal_zones"] == ["inner_slot"]
                            for r in eligible))

    def test_g9_preserves_exact_matched_zones_as_distinct_route_evidence(self):
        route = dict(
            action="wrist", target="low_glove", unit="EV:F1",
            creation="", origin="", setup_player_ids=[], defense_goals=[],
            creation_goals=[],
            scorer_goals=[
                {"gameId": "own", "eventId": "1", "goalZone": "inner_slot"},
                {"gameId": "own", "eventId": "2", "goalZone": "outer_slot"},
            ],
            goalie_goals=[
                {"gameId": "against", "eventId": "1", "goalZone": "inner_slot"},
                {"gameId": "against", "eventId": "2", "goalZone": "outer_slot"},
            ],
            facts=dict(shooting_orientation=True, deployment=True,
                       independent_recipient=False),
        )
        axes = evidence_axes(route)
        self.assertIn("scorer_goal_zone_match:inner_slot", axes)
        self.assertIn("scorer_goal_zone_match:outer_slot", axes)
        self.assertNotIn("scorer_goal_zone_matches_target_goalie_goal_zone", axes)

    def test_g9_compares_exact_zone_routes_without_treating_different_zones_as_equal(self):
        players = [{"game_id": str(i), "player_id": str(i)} for i in range(3)]
        zone_sets = [
            ["inner_slot", "outer_slot"],
            ["inner_slot"],
            ["crease"],
        ]
        established = []
        for i, (player, zones) in enumerate(zip(players, zone_sets)):
            own = [{"gameId": f"own-{i}", "eventId": str(j),
                    "goalZone": zone} for j, zone in enumerate(zones)]
            conceded = [{"gameId": f"against-{i}", "eventId": str(j),
                         "goalZone": zone, "goalieTarget": "low_glove"}
                        for j, zone in enumerate(zones)]
            route = dict(
                action="wrist", target="low_glove", unit="EV:F1",
                creation="", origin="", setup_player_ids=[], defense_goals=[],
                creation_goals=[], scorer_goals=own, goalie_goals=conceded,
                facts=dict(shooting_orientation=True, deployment=True,
                           independent_recipient=False),
            )
            conclusion = dict(
                scorer_owned_goal_events=[[e["gameId"], e["eventId"]] for e in own],
                goalie_concession_events=[[e["gameId"], e["eventId"]] for e in conceded],
            )
            established.append((player, route, conclusion))

        records = []
        selected = resolve_collectively(
            players, established, lambda gate, **row: records.append(row),
            whole_slate=True,
        )
        # All three have exact credited-goal zone alignment. Candidate 0
        # has two matched zones; candidates 1 and 2 remain distinct one-zone
        # profiles. Three candidates fit the Core without an arbitrary cutoff.
        self.assertEqual([p["player_id"] for p in selected], ["0", "1", "2"])
        profiles = {tuple(r["g9_candidate_profile"]): r for r in records
                    if "g9_candidate_profile" in r}
        self.assertEqual(profiles[("0", "0")]["matched_zone_count"], 2)
        self.assertEqual(profiles[("1", "1")]["matched_zone_count"], 1)
        self.assertEqual(profiles[("2", "2")]["matched_zone_count"], 1)
        self.assertFalse(any("better_supported" in r for r in records))

    def test_g9_known_zone_mismatch_is_not_core_eligible(self):
        players = [{"game_id": str(i), "player_id": str(i)} for i in range(3)]
        established = []
        for i, player in enumerate(players):
            scorer_xy = [70, 10] if i < 2 else [30, 0]
            own = {"gameId": f"own-{i}", "eventId": "own-goal",
                   "finishingAction": "wrist", "shot_origin_xy": scorer_xy}
            conceded = {"gameId": f"against-{i}", "eventId": "goal-against",
                        "finishingAction": "wrist", "goalieTarget": "low_glove",
                        "shot_origin_xy": [72, -12]}
            route = dict(
                action="wrist", target="low_glove", unit="EV:F1",
                creation="", origin="", setup_player_ids=[], defense_goals=[],
                creation_goals=[], scorer_goals=[own], goalie_goals=[conceded],
                facts=dict(shooting_orientation=True, deployment=True,
                           independent_recipient=False),
            )
            conclusion = dict(
                scorer_owned_goal_events=[[own["gameId"], own["eventId"]]],
                goalie_concession_events=[[conceded["gameId"], conceded["eventId"]]],
            )
            established.append((player, route, conclusion))

        records = []
        selected = resolve_collectively(
            players, established, lambda gate, **row: records.append(row),
            whole_slate=True,
        )
        self.assertEqual(selected, [])
        mismatch = [r for r in records
                    if r.get("core_candidate") == ["2", "2"]]
        self.assertTrue(mismatch)
        self.assertEqual(mismatch[0]["goal_zone_alignment"]["status"], "CONTRADICTED")
        self.assertFalse(mismatch[0]["core_eligible"])

    def test_g9_missing_goal_zone_remains_unknown_not_contradicted(self):
        route = dict(
            scorer_goals=[{"gameId": "own", "eventId": "1"}],
            goalie_goals=[{"gameId": "against", "eventId": "2"}],
        )
        alignment = scorer_goal_zone_alignment(route)
        self.assertEqual(alignment["status"], "UNKNOWN")
        self.assertEqual(alignment["scorer_goal_zones"], [])
        self.assertEqual(alignment["target_goalie_conceded_goal_zones"], [])

    def test_only_prior_gate_passers_enter_the_next_gate(self):
        ledger, roster = fixture()
        result = run(ledger, roster, DAY)
        trace = result["gate_trace"]
        # G2 shooter archetype is independent; G3 hand, G4 mechanism,
        # G5 access, G6 defense, G7 creation, and G8 finisher ownership
        # each remove their own mismatches.
        self.assertEqual(len(trace["G2"]["records"]), 7)
        self.assertEqual(len(trace["G3"]["records"]), 7)
        self.assertEqual(len(trace["G4"]["records"]), 6)  # p1 failed handedness
        self.assertEqual(len(trace["G5"]["records"]), 5)  # p2 failed mechanism
        self.assertEqual(len(trace["G6"]["records"]), 4)  # p3 had no deployment
        self.assertEqual(len(trace["G7"]["records"]), 4)  # p4's different origin does not matter
        self.assertEqual(len(trace["G8"]["records"]), 3)  # p5 had no creation chain
        self.assertEqual([r["player_id"] for r in result["evaluated"]], ["p0", "p4"])
        self.assertEqual(result["gate_progression"]["G8"]["eliminated"], 1)
        g8 = next(r for r in trace["G8"]["records"] if r["player_id"] == "p6")
        self.assertEqual(g8["ownership"][0]["decision"], "ELIMINATED")
        self.assertEqual(g8["ownership"][0]["candidate_role"], "setup")

    def test_g6_uses_defense_archetype_and_hand_not_origin_goalie_or_target(self):
        ledger, roster = fixture()
        for plan in ledger["opportunities"]:
            plan.pop("opportunity_origin", None)
            plan.pop("defensive_breakdown", None)
        result = run(ledger, roster, DAY)
        rows = result["gate_trace"]["G6"]["records"]
        self.assertEqual(len(rows), 4)
        for row in rows:
            self.assertEqual(row["decision"], "PASS")
            self.assertEqual(row["defensive_support"][0]["goal_event_ids"], [["team-defense", "1"]])

    def test_g6_distinguishes_an_opposite_hand_from_missing_hand(self):
        for value, expected in (("right", "ELIMINATED"), (None, "PENDING")):
            ledger, roster = fixture()
            event = next(e for e in ledger["historicalOfficialPbpEvents"]
                         if e["gameId"] == "team-defense")
            event["shooterHandedness"] = value
            result = run(ledger, roster, DAY)
            rows = result["gate_trace"]["G6"]["records"]
            self.assertEqual(len(rows), 4)
            self.assertTrue(all(r["decision"] == expected and not r["advanced"] for r in rows))
            self.assertFalse(result["gate_trace"]["G7"]["records"])

    def test_g7_does_not_require_historical_assister_on_current_unit(self):
        ledger, roster = fixture()
        event = next(e for e in ledger["historicalOfficialPbpEvents"]
                     if e["gameId"] == "own-p0")
        event["assist1PlayerId"] = "former-teammate"
        result = run(ledger, roster, DAY)
        row = next(r for r in result["gate_trace"]["G7"]["records"]
                   if r["player_id"] == "p0")
        self.assertEqual(row["decision"], "PASS")

    def test_g2_archetype_is_independent_of_target_goalie(self):
        ledger, roster = fixture()
        result = run(ledger, roster, DAY)
        g2 = next(r for r in result["gate_trace"]["G2"]["records"] if r["player_id"] == "p2")
        self.assertEqual(g2["decision"], "PASS")
        self.assertEqual(g2["shooter_archetype"]["finishing_actions"], ["wrist"])
        g4 = next(r for r in result["gate_trace"]["G4"]["records"] if r["player_id"] == "p2")
        self.assertEqual(g4["decision"], "ELIMINATED")
        self.assertTrue(g2["independent_of_target_goalie"])

    def test_g3_joins_official_goal_events_to_permanent_scorer_positions(self):
        ledger, roster = fixture()
        ledger["permanent_player_profiles"] = {
            "goalies": {
                "AG": {
                    "verified_concessions_by_shooter_hand_position": {
                        "L-F": 0, "R-F": 0, "L-D": 0, "R-D": 0,
                    },
                    "hand_position_concession_event_count": 0,
                    "hand_position_concession_events": [],
                }
            },
            "skaters": {
                "p0": {
                    "shooting_hand": "L", "position": "D", "position_group": "defense",
                    "handedness_evidence": [{"hand": "L", "source": BIOS}],
                },
                "p1": {
                    "shooting_hand": "R", "position": "C", "position_group": "forward",
                    "handedness_evidence": [{"hand": "R", "source": BIOS}],
                },
                "opponent1": {"position": "D", "position_group": "defense"},
                "opponent2": {"position": "D", "position_group": "defense"},
                "opponent5": {"position": "C", "position_group": "forward"},
            },
        }
        out = run(ledger, roster, DAY)
        rows = {r["player_id"]: r for r in out["gate_trace"]["G3"]["records"]}
        self.assertEqual(rows["p0"]["hand_position_bucket"], "L-D")
        self.assertEqual(rows["p0"]["target_goalie_credited_goals_by_hand_position"]["L-D"], 2)
        self.assertEqual(rows["p0"]["decision"], "PASS")
        self.assertEqual(rows["p1"]["hand_position_bucket"], "R-F")
        self.assertEqual(rows["p1"]["decision"], "ELIMINATED")

    def test_g3_does_not_fall_back_to_hand_only_when_permanent_goalie_profile_has_no_position_events(self):
        ledger, roster = fixture()
        ledger["permanent_player_profiles"] = {
            "goalies": {
                "AG": {
                    "verified_concessions_by_shooter_hand_position": {
                        "L-F": 0, "R-F": 0, "L-D": 0, "R-D": 0,
                    },
                    "hand_position_concession_event_count": 1,
                    "hand_position_concession_events": [
                        {"gameId": "goalie-ag", "eventId": "unverified-1", "hand": "L", "position": "C",
                         "evidence_status": "unverified"},
                    ],
                }
            },
            "skaters": {
                "p0": {
                    "shooting_hand": "L", "position": "C", "position_group": "forward",
                    "handedness_evidence": [{"hand": "L", "source": BIOS}],
                },
            },
        }
        out = run(ledger, roster, DAY)
        row = next(r for r in out["gate_trace"]["G3"]["records"] if r["player_id"] == "p0")
        self.assertEqual(row["hand_position_bucket"], "L-F")
        self.assertEqual(row["decision"], "PENDING")
        self.assertFalse(row["advanced"])

    def test_g4_matches_independent_capability_to_target_goalie_vulnerability(self):
        ledger, roster = fixture()
        result = run(ledger, roster, DAY)
        g4 = next(r for r in result["gate_trace"]["G4"]["records"] if r["player_id"] == "p0")
        self.assertEqual(g4["decision"], "PASS")
        own_goal = next(e for e in ledger["historicalOfficialPbpEvents"] if e["shooterId"] == "p0")
        goalie_goal = next(e for e in ledger["historicalOfficialPbpEvents"] if e["goalieId"] == "AG")
        self.assertNotEqual(own_goal["goalieId"], goalie_goal["goalieId"])
        self.assertEqual(g4["aligned_mechanisms"][0]["action"], "put_back")
        self.assertEqual(g4["aligned_mechanisms"][0]["target"], "low_glove")

    def test_g0_uses_goals_conceded_before_route_breadth_and_never_team_defense(self):
        ledger, roster = fixture()
        # Give the other goalie a second distinct concession route but fewer total goals.
        ledger["historicalOfficialPbpEvents"].append(
            goal("goalie-hg", 2, "opponent4", "HG", action="wrist", target="blocker_side",
                 against="HOME", origin="rush", breakdown="missed_clear")
        )
        result = run(ledger, roster, DAY)
        g0 = result["gate_trace"]["G0"]["records"][0]
        self.assertEqual(g0["attacking_side"], "home")
        self.assertEqual(g0["target_goalie"], "AG")
        self.assertEqual(g0["opponent_vulnerability"]["home"]["goalie_goals_conceded"], 3)
        self.assertNotIn("team_goals_conceded", g0["opponent_vulnerability"]["home"])
        self.assertTrue(g0.get("no_team_defense_comparison_at_G0", True))


if __name__ == "__main__":
    unittest.main()
