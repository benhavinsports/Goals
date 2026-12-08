import copy
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ENGINE = Path(__file__).parents[1] / "unrestricted" / "run_g0_g10.py"
DAY = "2026-12-03"
A = {"source": "fixture", "published_at": "2026-12-03T17:00:00Z"}
V = dict(A, date=DAY, mode="projected")


def fixture(n=3):
    start = "2026-12-04T00:00:00Z"
    ledger = dict(V, as_of="2026-12-03T20:00:00Z",
                  slate=dict(A, date=DAY, game_ids=[str(i) for i in range(n)]),
                  games=[], historicalOfficialPbpEvents=[], opportunities=[], deployments=[])
    roster = []
    for i in range(n):
        game_id, team, away = str(i), f"home{i}", f"away{i}"
        player_id, goalie, home = f"p{i}", f"ag{i}", f"hg{i}"
        ledger["games"].append(dict(V, game_id=game_id, start_utc=start, home_team=team,
                                    away_team=away, home_goalie=home, away_goalie=goalie,
                                    home_skater_ids=[player_id], away_skater_ids=[f"other{i}"]))
        roster.append(dict(V, game_id=game_id, team=team, player_id=player_id,
                           player=f"Player {i}", goalie=goalie, shoots="left"))
        # G0 selects the home attack against the goalie with the broader
        # distinct credited-concession route set; away roster is not eligible.
        roster.append(dict(V, game_id=game_id, team=away, player_id=f"other{i}",
                           player=f"Away Player {i}", goalie=home, shoots="right"))
        ledger["opportunities"].append(dict(V, game_id=game_id, team=team, unit="EV1",
                                            start_utc=start, finishing_role="finisher",
                                            action="put_back", goalie_target="low_glove",
                                            shooting_orientation="left", creation="own_rebound",
                                            opportunity_origin="recovery", defensive_breakdown="lost_mark"))
        ledger["deployments"].append(dict(V, game_id=game_id, team=team, unit="EV1",
                                          player_id=player_id, role="finisher"))
        goal = dict(A, type="goal", credited=True, date="2026-11-29", gameId=200+i,
                    finishingAction="one_timer", goalieTarget="high_blocker")
        events = [
            dict(goal, eventId=1, shooterId="different", goalieId=home),
            dict(goal, eventId=2, shooterId="different", goalieId=goalie),
            dict(goal, eventId=3, shooterId="different", goalieId=goalie,
                 finishingAction="put_back", goalieTarget="low_glove", againstTeamId=away,
                 opportunityOrigin="recovery", defensiveBreakdown="lost_mark"),
            dict(goal, eventId=4, shooterId=player_id, goalieId="unrelated",
                 finishingAction="put_back", goalieTarget="five_hole", delivery="own_rebound"),
        ]
        ledger["historicalOfficialPbpEvents"].extend(events)
    return ledger, roster


def invoke(ledger, roster):
    with tempfile.TemporaryDirectory() as root:
        here = Path(root)
        (here / "ledger").write_text(json.dumps(ledger))
        (here / "roster").write_text(json.dumps(roster))
        return json.loads(subprocess.check_output([sys.executable, str(ENGINE),
                          str(here / "ledger"), str(here / "roster"), DAY], text=True))


class GateRunnerTests(unittest.TestCase):
    def test_three_and_four_player_gate_execution_no_identical_prior_goal_required(self):
        for n in (3, 4):
            ledger, roster = fixture(n)
            out = invoke(ledger, roster)
            self.assertEqual(list(out["gate_trace"]), [f"G{i}" for i in range(11)])
            self.assertTrue(out["certified"], out["missing_evidence"])
            self.assertEqual(len(out["core"]), n)
            self.assertEqual(out["stage"], "projected")
            for row in out["core"]:
                own = row["routes"][0]["scorer_goals"][0]
                concession = row["routes"][0]["goalie_goals"][0]
                self.assertNotEqual(own["goalieTarget"], concession["goalieTarget"])
                self.assertNotEqual(own["goalieId"], concession["goalieId"])

    def test_whole_slate_keeps_multiple_independent_same_game_frontier_candidates(self):
        ledger, roster = fixture(3)
        ledger["whole_slate"] = True
        extra = dict(roster[0], player_id="extra", player="Extra")
        roster.append(extra)
        ledger["games"][0]["home_skater_ids"].append("extra")
        ledger["opportunities"].append(dict(
            ledger["opportunities"][0], unit="EV2"
        ))
        ledger["deployments"].append(dict(
            ledger["deployments"][0], player_id="extra", unit="EV2"
        ))
        own = dict(ledger["historicalOfficialPbpEvents"][3],
                   eventId=5, shooterId="extra", goalieId="unrelated",
                   goalieTarget="five_hole")
        ledger["historicalOfficialPbpEvents"].append(own)
        out = invoke(ledger, roster)
        self.assertTrue(out["certified"], out["missing_evidence"])
        self.assertEqual(len(out["core"]), 4)
        self.assertEqual({p["player_id"] for p in out["core"]},
                         {"p0", "extra", "p1", "p2"})
        matchup = next(x for x in out["gate_trace"]["G9"]["records"]
                       if x.get("matchup_game_id") == "0")
        self.assertEqual({tuple(x) for x in matchup["matchup_frontier"]},
                         {("0", "p0"), ("0", "extra")})
        self.assertIsNone(matchup["matchup_survivor"])

    def test_whole_slate_matches_independent_scorer_capability_to_goalie_weakness(self):
        ledger, roster = fixture(3)
        ledger["whole_slate"] = True
        # Each skater scored the same finishing action against an unrelated
        # goalie and at a different net-entry target. The target goalie has
        # independently conceded that action at tonight's target. No
        # head-to-head goalie identity or identical prior target is required.
        out = invoke(ledger, roster)
        self.assertTrue(out["certified"], out["missing_evidence"])
        self.assertEqual(len(out["core"]), 3)
        for row in out["core"]:
            route = row["routes"][0]
            own = route["scorer_goals"][0]
            conceded = route["goalie_goals"][0]
            self.assertNotEqual(own["goalieId"], conceded["goalieId"])
            self.assertNotEqual(own["goalieTarget"], route["target"])
            self.assertEqual(own["finishingAction"], conceded["finishingAction"])
            self.assertEqual(conceded["goalieTarget"], route["target"])
        alignments = [x for x in out["gate_trace"]["G9"]["records"]
                      if x.get("direct_capability_vulnerability_alignment")]
        self.assertEqual(len(alignments), 3)
        self.assertTrue(all(x["scorer_action_capability"] and x["target_goalie_concession"]
                            for x in alignments))

    def test_whole_slate_does_not_promote_one_sided_profiles_into_core(self):
        ledger, roster = fixture(3)
        ledger["whole_slate"] = True
        # Player 0 has shooter capability but no matching target-goalie weakness.
        ledger["historicalOfficialPbpEvents"][2]["finishingAction"] = "wrist"
        # Player 1 has a target-goalie concession but no own credited-goal capability.
        ledger["historicalOfficialPbpEvents"][7]["shooterId"] = "different-player"
        out = invoke(ledger, roster)
        self.assertEqual(out["core"], [])
        alignments = [x for x in out["gate_trace"]["G9"]["records"]
                      if x.get("direct_capability_vulnerability_alignment")]
        self.assertEqual({tuple(x["core_candidate"]) for x in alignments}, {("2", "p2")})
        self.assertTrue(any(x["gate"] == "G9" and
                            "fewer than three recipients" in x["reason"]
                            for x in out["missing_evidence"]))

    def test_g6_joins_current_origin_to_independent_opponent_breakdown(self):
        for outcome, mutate in (
            (["lost_mark"], lambda event: None),
            ([], lambda event: event.update(againstTeamId="another-team")),
            ([], lambda event: event.update(opportunityOrigin="rush")),
            ([], lambda event: event.pop("defensiveBreakdown")),
        ):
            ledger, roster = fixture()
            ledger["opportunities"][0].pop("defensive_breakdown")
            mutate(ledger["historicalOfficialPbpEvents"][2])
            out = invoke(ledger, roster)
            evidence, = next(r["defense"] for r in out["gate_trace"]["G6"]["records"]
                             if r["player_id"] == "p0")
            self.assertEqual(evidence["opponent_breakdowns"], outcome)
            self.assertEqual(bool(evidence["defense_goals"]), bool(outcome))

    def test_g9_keeps_defense_axis_without_an_identical_goalie_concession(self):
        from unrestricted.run_g0_g10 import evidence_axes
        defense = {"gameId": "101", "eventId": "5", "defensiveBreakdown": "beaten_to_net"}
        goalie = {"gameId": "102", "eventId": "8"}
        axes = evidence_axes(dict(scorer_goals=[], goalie_goals=[goalie], defense_goals=[defense],
                                  setup_player_ids=[], target="blocker", creation="", origin="rush",
                                  facts={}))
        self.assertEqual(axes["opponent_defensive_breakdown_on_same_origin"], [("101", "5")])
        self.assertNotIn("opponent_goalie_and_defense_same_play", axes)

    def test_g0_selects_one_side_and_g1_censuses_only_that_full_pool(self):
        ledger, roster = fixture()
        out = invoke(ledger, roster)
        g0 = out["gate_trace"]["G0"]["records"][0]
        self.assertEqual(g0["attacking_side"], "home")
        g1 = [r for r in out["gate_trace"]["G1"]["records"] if r["game_id"] == "0"]
        self.assertEqual([r["team"] for r in g1], ["home0"])
        self.assertEqual(g1[0]["eligible_player_ids"], ["p0"])

    def test_g3_compares_player_hand_to_target_goalie_concessions_not_self_orientation(self):
        ledger, roster = fixture()
        player = next(p for p in roster if p["player_id"] == "p0")
        player.update(shoots="left", shoots_source="fixture",
                      shoots_published_at="2026-12-03T17:00:00Z")
        conceded = ledger["historicalOfficialPbpEvents"][2]
        conceded.update(shooterHandedness="left",
                        shooterHandednessSource="fixture",
                        shooterHandednessPublishedAt="2026-12-03T17:00:00Z")
        out = invoke(ledger, roster)
        g3 = next(r for r in out["gate_trace"]["G3"]["records"]
                  if r.get("player_id") == "p0")
        route = next(r for r in out["evaluated"] if r["player_id"] == "p0")["routes"][0]
        self.assertEqual(g3["shoots"], "left")
        self.assertEqual(g3["opposing_goalie_concession_handedness"], ["left"])
        self.assertTrue(g3["hand_matches_target_goalie_concession"])
        self.assertTrue(route["facts"]["shooting_orientation"])

    def test_g3_does_not_pass_by_comparing_player_hand_to_itself(self):
        ledger, roster = fixture()
        player = next(p for p in roster if p["player_id"] == "p0")
        player.update(shoots="left", shoots_source="fixture",
                      shoots_published_at="2026-12-03T17:00:00Z")
        conceded = ledger["historicalOfficialPbpEvents"][2]
        conceded.update(shooterHandedness="right",
                        shooterHandednessSource="fixture",
                        shooterHandednessPublishedAt="2026-12-03T17:00:00Z")
        # The old opportunity field mirrors the player's own hand. It must
        # not substitute for an independent target-goalie concession match.
        out = invoke(ledger, roster)
        g3 = next(r for r in out["gate_trace"]["G3"]["records"]
                  if r.get("player_id") == "p0")
        route = next(r for r in out["evaluated"] if r["player_id"] == "p0")["routes"][0]
        self.assertEqual(g3["opposing_goalie_concession_handedness"], ["right"])
        self.assertFalse(g3["hand_matches_target_goalie_concession"])
        self.assertFalse(route["facts"]["shooting_orientation"])

    def test_g4_mechanism_is_not_filtered_by_g3_handedness(self):
        ledger, roster = fixture()
        ledger["historicalOfficialPbpEvents"][2].update(
            shooterHandedness="right", shooterHandednessSource="fixture",
            shooterHandednessPublishedAt="2026-12-03T17:00:00Z")
        out = invoke(ledger, roster)
        g4 = next(r for r in out["gate_trace"]["G4"]["records"] if r["player_id"] == "p0")
        self.assertEqual(g4["mechanism"][0]["goalie_goals"][0]["eventId"], 3)
        g3 = next(r for r in out["gate_trace"]["G3"]["records"] if r["player_id"] == "p0")
        self.assertIn("right", g3["opposing_goalie_concession_handedness"])

    def test_g7_creation_history_is_independent_of_g4_finishing_action(self):
        ledger, roster = fixture()
        ledger["historicalOfficialPbpEvents"][3]["finishingAction"] = "wrist_shot"
        out = invoke(ledger, roster)
        g4 = next(r for r in out["gate_trace"]["G4"]["records"] if r["player_id"] == "p0")
        g7 = next(r for r in out["gate_trace"]["G7"]["records"] if r["player_id"] == "p0")
        self.assertEqual(g4["mechanism"][0]["scorer_goals"], [])
        self.assertEqual(g7["creation"][0]["creation_goals"][0]["eventId"], 4)

    def test_g7_uses_credited_setup_assist_without_delivery_annotation(self):
        ledger, roster = fixture()
        helper = dict(roster[0], player_id="helper", player="Helper", shoots="right")
        roster.append(helper)
        ledger["games"][0]["home_skater_ids"].append("helper")
        opportunity = ledger["opportunities"][0]
        opportunity.update(setup_role="setup", creation=None, setup_player_ids=["helper"])
        ledger["deployments"].append(dict(
            ledger["deployments"][0], player_id="helper", role="setup"
        ))
        own_goal = ledger["historicalOfficialPbpEvents"][3]
        own_goal.pop("delivery", None)
        own_goal["assist1PlayerId"] = "helper"
        out = invoke(ledger, roster)
        row = next(x for x in out["evaluated"] if x["player_id"] == "p0")
        route = next(r for r in row["routes"] if r["action"] == "put_back")
        self.assertEqual(route["setup_player_ids"], ["helper"])
        self.assertEqual(route["creation_goals"][0]["eventId"], 4)
        self.assertTrue(route["facts"]["puck_creation"])

    def test_unresolved_setup_does_not_erase_known_finisher_ownership(self):
        ledger, roster = fixture()
        ledger["opportunities"][0]["setup_role"] = "creator"
        out = invoke(ledger, roster)
        route = out["evaluated"][0]["routes"][0]
        self.assertEqual(route["status"], "recipient_identified")
        self.assertEqual(route["setup_status"], "setup_unresolved")
        self.assertTrue(route["facts"]["deployment"])
        self.assertEqual(route["facts"]["independent_recipient"], True)
        self.assertTrue(out["certified"])

    def test_same_game_independent_role_is_allowed(self):
        ledger, roster = fixture()
        roster.append(dict(roster[0], player_id="extra", player="Extra"))
        ledger["games"][0]["home_skater_ids"].append("extra")
        opp = ledger["opportunities"][0]
        ledger["opportunities"].append(dict(opp, unit="EV2"))
        ledger["deployments"].append(dict(ledger["deployments"][0], player_id="extra", unit="EV2"))
        old = ledger["historicalOfficialPbpEvents"][3]
        ledger["historicalOfficialPbpEvents"].append(dict(old, eventId=5, shooterId="extra"))
        out = invoke(ledger, roster)
        self.assertEqual(len(out["core"]), 4)
        self.assertEqual(sum(r["game_id"] == "0" for r in out["core"]), 2)

    def test_incomplete_selected_attack_pool_reports_coverage_and_certification(self):
        ledger, roster = fixture(4)
        incomplete_roster = [p for p in roster if p["player_id"] != "p3"]
        out = invoke(ledger, incomplete_roster)
        self.assertFalse(out["certified"])
        # Coverage and certification are checked here, not Core cardinality.
        self.assertTrue(any(x["gate"] == "G1" for x in out["blocking_errors"]))
        self.assertEqual(len(out["gate_trace"]["G9"]["records"][0]["complete_pool_games"]), 3)

    def test_shot_or_hindsight_does_not_create_goalie_concession_evidence(self):
        for update in (dict(type="shot-on-goal"), dict(date=DAY),
                       dict(credited=False),
                       dict(published_at="2026-12-03T21:00:00Z")):
            ledger, roster = fixture()
            # Keep independently credited goalie-goal evidence on the target
            # side; invalid shot/future/uncredited rows must not decide G0.
            extra = dict(ledger["historicalOfficialPbpEvents"][1],
                         goalieId="ag0", eventId=20, shooterId="another")
            extra.pop("finishingAction", None)
            extra.pop("goalieTarget", None)
            ledger["historicalOfficialPbpEvents"].append(extra)
            ledger["historicalOfficialPbpEvents"][2].update(update)
            ledger["historicalOfficialPbpEvents"][3].update(update)
            out = invoke(ledger, roster)
            g0 = out["gate_trace"]["G0"]["records"][0]
            self.assertEqual(g0["attacking_sides"], ["home"], update)
            self.assertEqual(g0["attacking_side"], "home", update)
            self.assertFalse(g0["route_tie_is_terminal"])

        # Missing route annotation is not the same as zero goals conceded:
        # use actual credited goalie goals as the next comparison.
        ledger, roster = fixture()
        ledger["historicalOfficialPbpEvents"][1]["goalieTarget"] = None
        ledger["historicalOfficialPbpEvents"][2]["goalieTarget"] = None
        out = invoke(ledger, roster)
        g0 = out["gate_trace"]["G0"]["records"][0]
        self.assertEqual(g0["goalie_profiles"]["home"], [])
        self.assertEqual(g0["attacking_side"], "home")
        self.assertEqual(g0["opponent_vulnerability"]["home"]["goalie_goals_conceded"], 2)
        self.assertEqual(g0["opponent_vulnerability"]["away"]["goalie_goals_conceded"], 1)

        # A broad rink-origin label neither proves nor invalidates an otherwise
        # source-backed action/goalie-target route.
        ledger, roster = fixture()
        baseline = invoke(ledger, roster)
        ledger["historicalOfficialPbpEvents"][2]["goalZone"] = "inner_slot"
        ledger["historicalOfficialPbpEvents"][3]["goalZone"] = "inner_slot"
        altered = invoke(ledger, roster)
        self.assertEqual([p["player_id"] for p in altered["core"]],
                         [p["player_id"] for p in baseline["core"]])

    def test_g0_selects_more_distinct_routes_when_profiles_are_incomparable(self):
        ledger, roster = fixture()
        ledger["historicalOfficialPbpEvents"].append(dict(
            ledger["historicalOfficialPbpEvents"][2], eventId=10,
            goalieId="ag0", shooterId="different",
            finishingAction="snap", goalieTarget="glove_side"))
        ledger["historicalOfficialPbpEvents"].append(dict(
            ledger["historicalOfficialPbpEvents"][2], eventId=11,
            goalieId="hg0", shooterId="different",
            finishingAction="slap", goalieTarget="blocker_side"))
        out = invoke(ledger, roster)
        g0 = out["gate_trace"]["G0"]["records"][0]
        self.assertEqual(len(g0["goalie_profiles"]["home"]), 3)
        self.assertEqual(len(g0["goalie_profiles"]["away"]), 2)
        self.assertEqual(g0["attacking_side"], "home")
        self.assertEqual(g0["attacking_sides"], ["home"])

    def test_g0_uses_distinct_goal_target_zones_when_route_counts_tie(self):
        ledger, roster = fixture()
        ledger["historicalOfficialPbpEvents"].append(dict(
            ledger["historicalOfficialPbpEvents"][2], eventId=12,
            goalieId="hg0", shooterId="different",
            finishingAction="wrist", goalieTarget="high_blocker"))
        out = invoke(ledger, roster)
        g0 = out["gate_trace"]["G0"]["records"][0]
        self.assertEqual(len(g0["goalie_profiles"]["home"]), 2)
        self.assertEqual(len(g0["goalie_profiles"]["away"]), 2)
        self.assertEqual(g0["attacking_side"], "home")

    def test_g0_route_and_zone_tie_falls_through_to_goalie_goals_conceded(self):
        ledger, roster = fixture()
        # Equalize both goalies' distinct route and target-zone profiles.
        ledger["historicalOfficialPbpEvents"].append(dict(
            ledger["historicalOfficialPbpEvents"][2], goalieId="hg0",
            againstTeamId="home0", eventId=10))
        # Add an actual credited goal against ag0 without route annotation.
        # It counts as a goal conceded, but does not invent a finishing route.
        extra = dict(ledger["historicalOfficialPbpEvents"][1],
                     goalieId="ag0", againstTeamId="away0", eventId=11)
        extra.pop("finishingAction", None)
        extra.pop("goalieTarget", None)
        ledger["historicalOfficialPbpEvents"].append(extra)
        out = invoke(ledger, roster)
        g0 = out["gate_trace"]["G0"]["records"][0]
        self.assertEqual(len(g0["goalie_profiles"]["home"]), 2)
        self.assertEqual(len(g0["goalie_profiles"]["away"]), 2)
        self.assertEqual(len({target for _, target in g0["goalie_profiles"]["home"]}), 2)
        self.assertEqual(len({target for _, target in g0["goalie_profiles"]["away"]}), 2)
        self.assertEqual(g0["attacking_side"], "home")
        self.assertEqual(g0["attacking_sides"], ["home"])
        self.assertEqual(g0["opponent_vulnerability"]["home"]["goalie_goals_conceded"], 3)
        self.assertEqual(g0["opponent_vulnerability"]["away"]["goalie_goals_conceded"], 2)
        self.assertEqual(g0["selection_basis"], "more actual credited goals conceded by the target goalie")
        self.assertFalse(g0["route_tie_is_terminal"])
        self.assertTrue(any(r["game_id"] == "0" for r in out["gate_trace"]["G1"]["records"]))

    def test_g0_equal_goalie_goals_falls_through_to_team_defensive_weakness(self):
        ledger, roster = fixture()
        # Equalize goalie routes, target zones and total goalie goals conceded.
        ledger["historicalOfficialPbpEvents"].append(dict(
            ledger["historicalOfficialPbpEvents"][2], goalieId="hg0",
            againstTeamId="home0", eventId=10))
        # A separately credited goal against home0 carries a documented
        # defensive breakdown but is not assigned to either target goalie.
        extra = dict(ledger["historicalOfficialPbpEvents"][2],
                     goalieId="other", againstTeamId="home0", eventId=11,
                     defensiveBreakdown="behind_coverage")
        extra.pop("finishingAction", None)
        extra.pop("goalieTarget", None)
        ledger["historicalOfficialPbpEvents"].append(extra)
        out = invoke(ledger, roster)
        g0 = out["gate_trace"]["G0"]["records"][0]
        self.assertEqual(g0["opponent_vulnerability"]["home"]["goalie_goals_conceded"], 2)
        self.assertEqual(g0["opponent_vulnerability"]["away"]["goalie_goals_conceded"], 2)
        self.assertEqual(g0["opponent_vulnerability"]["home"]["defensive_breakdown_events"], 1)
        self.assertEqual(g0["opponent_vulnerability"]["away"]["defensive_breakdown_events"], 2)
        self.assertEqual(g0["attacking_side"], "away")
        self.assertEqual(g0["selection_basis"], "weaker documented team-defense concession profile")

    def test_shared_finishing_assignment_keeps_both_candidates_in_the_full_pool(self):
        ledger, roster = fixture()
        roster.append(dict(roster[0], player_id="challenger", player="Challenger"))
        ledger["games"][0]["home_skater_ids"].append("challenger")
        ledger["deployments"].append(dict(ledger["deployments"][0], player_id="challenger"))
        out = invoke(ledger, roster)
        profiles = out["gate_trace"]["G9"]["records"][0]["candidate_profiles"]
        shared = [x for x in profiles if x["player_id"] in {"p0", "challenger"} and x["routes"]]
        self.assertEqual({x["player_id"] for x in shared}, {"p0", "challenger"})
        self.assertTrue(all(x["routes"][0]["current_role_status"] == "shared_finishing_role"
                            for x in shared))
        self.assertIn(len(out["core"]), (0, 3, 4))

    def test_complete_3_remaining_not_valid_when_schedule_missing_expected_game(self):
        ledger, roster = fixture()
        ledger["slate"]["game_ids"].append("missing")
        self.assertFalse(invoke(ledger, roster)["certified"])

    def test_freeze_and_projected_confirmed_separation(self):
        ledger, roster = fixture()
        later = copy.deepcopy(ledger)
        later["as_of"] = later["games"][0]["start_utc"]
        self.assertFalse(invoke(later, roster)["certified"])
        later["whole_slate"] = True
        live = invoke(later, roster)
        self.assertEqual(len(live["gate_trace"]["G0"]["records"]), len(later["games"]))
        self.assertEqual(len(live["core"]), 3)
        self.assertFalse(live["pregame"])
        ledger["mode"] = "confirmed"
        self.assertFalse(invoke(ledger, roster)["certified"])

    def test_no_order_based_cutoff_if_five_supported(self):
        ledger, roster = fixture(5)
        out = invoke(ledger, roster)
        self.assertFalse(out["core"])
        self.assertEqual(len(out["gate_trace"]["G9"]["records"][0]["supported"]), 5)


    def test_g9_keeps_g6_g7_independent_from_g4_route_identity(self):
        ledger, roster = fixture(5)
        for i in range(4):
            ledger["historicalOfficialPbpEvents"][4*i+3]["goalieTarget"] = "low_glove"
        # Candidate 4 arrives at the same finishing action/net-entry route
        # through a different creation and defensive-breakdown situation.
        # G6/G7 must remain independent evidence, not split the G4 route key.
        ledger["opportunities"][4].update(
            creation="pass", opportunity_origin="rush",
            defensive_breakdown="lost_gap")
        out = invoke(ledger, roster)
        self.assertTrue(out["certified"], out["missing_evidence"])
        self.assertEqual({p["player_id"] for p in out["core"]},
                         {"p0", "p1", "p2", "p3"})
        self.assertTrue(any(
            row.get("better_supported") == ["0", "p0"]
            and row.get("challenger") == ["4", "p4"]
            for row in out["gate_trace"]["G9"]["records"]
        ))

    def test_g9_retains_equally_supported_distinct_routes(self):
        ledger, roster = fixture(4)
        actions = ("wrist", "snap", "deflection", "slap")
        targets = ("glove_side", "blocker_side", "five_hole", "over_shoulder")
        for i, (action, target) in enumerate(zip(actions, targets)):
            ledger["opportunities"][i]["action"] = action
            ledger["opportunities"][i]["goalie_target"] = target
            ledger["historicalOfficialPbpEvents"][4*i+2].update(
                finishingAction=action, goalieTarget=target)
            ledger["historicalOfficialPbpEvents"][4*i+3].update(
                finishingAction=action, goalieTarget=target)
        out = invoke(ledger, roster)
        self.assertTrue(out["certified"], out["missing_evidence"])
        self.assertEqual(len(out["core"]), 4)
        self.assertEqual({p["player_id"] for p in out["core"]},
                         {"p0", "p1", "p2", "p3"})
        g9 = out["gate_trace"]["G9"]["records"]
        self.assertFalse(any(row.get("better_supported") for row in g9))

    def test_g9_compares_distinct_mechanisms_collectively(self):
        ledger, roster = fixture(5)
        for i in range(4):
            ledger["historicalOfficialPbpEvents"][4*i+3]["goalieTarget"] = "low_glove"
        ledger["opportunities"][4].update(action="snap", goalie_target="blocker_side")
        ledger["historicalOfficialPbpEvents"][19].update(finishingAction="snap")
        out = invoke(ledger, roster)
        self.assertEqual({p["player_id"] for p in out["core"]},
                         {"p0", "p1", "p2", "p3"})
        self.assertTrue(any(row.get("challenger") == ["4", "p4"]
                            for row in out["gate_trace"]["G9"]["records"]))

    def test_g9_resolves_five_supported_by_direct_corroboration(self):
        ledger, roster = fixture(5)
        # All five satisfy previous gate evidence. Four have direct witnesses
        # demonstrating their own proposed net-entry, the other is only an
        # independently documented finishing action against a different target.
        for i in range(4):
            ledger["historicalOfficialPbpEvents"][4*i+3]["goalieTarget"] = "low_glove"
        out = invoke(ledger, roster)
        self.assertTrue(out["certified"], out["missing_evidence"])
        self.assertEqual({p["player_id"] for p in out["core"]}, {"p0", "p1", "p2", "p3"})
        g9 = out["gate_trace"]["G9"]["records"]
        self.assertEqual(len(g9[0]["supported"]), 5)
        self.assertTrue(any(r.get("better_supported") == ["0", "p0"]
                            and r.get("challenger") == ["4", "p4"]
                            for r in g9))
        reversed_out = invoke(dict(ledger, games=ledger["games"][::-1]), roster[::-1])
        self.assertEqual(reversed_out["gate_trace"]["G10"], out["gate_trace"]["G10"])

    def test_g9_removes_dominated_challengers_before_counting_core(self):
        ledger, roster = fixture(4)
        # Two players have the same direct route corroboration; the other two
        # remain weaker challengers. The machine must not count defeated names
        # as extra Core recipients just to reach three.
        for i in (0, 1):
            ledger["historicalOfficialPbpEvents"][4*i+3]["goalieTarget"] = "low_glove"
        out = invoke(ledger, roster)
        self.assertFalse(out["core"])
        g9 = out["gate_trace"]["G9"]["records"]
        self.assertTrue(any(set(tuple(x) for x in row.get("defeated_challengers", [])) ==
                            {("2", "p2"), ("3", "p3")} for row in g9))
        self.assertEqual(out["collective_frontier"], [["0", "p0"], ["1", "p1"]])
        self.assertEqual(out["matchup_survivors"], [["0", "p0"], ["1", "p1"], ["2", "p2"], ["3", "p3"]])
        self.assertTrue(any(x["gate"] == "G9" and "fewer than three recipients" in x["reason"]
                            for x in out["missing_evidence"]))

    def test_g9_keeps_both_supported_shared_finishers_without_forcing_a_cutoff(self):
        ledger, roster = fixture(4)
        roster.append(dict(roster[0], player_id="challenger", player="Challenger"))
        ledger["games"][0]["home_skater_ids"].append("challenger")
        ledger["deployments"].append(dict(ledger["deployments"][0], player_id="challenger"))
        for i in range(3):
            ledger["historicalOfficialPbpEvents"][4*i+3]["goalieTarget"] = "low_glove"
        finish = ledger["historicalOfficialPbpEvents"][3]
        ledger["historicalOfficialPbpEvents"].append(dict(finish, eventId=7, shooterId="challenger"))
        out = invoke(ledger, roster)
        self.assertFalse(out["core"])
        profiles = out["gate_trace"]["G9"]["records"][0]["candidate_profiles"]
        shared = {p["player_id"] for p in profiles if p["routes"] and
                  p["routes"][0]["current_role_status"] == "shared_finishing_role"}
        self.assertEqual(shared, {"p0", "challenger"})
        records = out["gate_trace"]["G9"]["records"]
        matchup = next(row for row in records if row.get("matchup_game_id") == "0")
        self.assertIsNone(matchup["matchup_survivor"])
        self.assertEqual(matchup["matchup_frontier"], [["0", "challenger"], ["0", "p0"]])
        # Both tied teammates can still lose the slate-wide comparison.
        # The local tie is not an incomparable slate-wide cutoff.
        self.assertEqual(out["collective_frontier"], [["1", "p1"], ["2", "p2"]])
        self.assertTrue(any(x["gate"] == "G9"
                            and "fewer than three recipients" in x["reason"]
                            and x.get("survivor_count") == 2
                            for x in out["missing_evidence"]))

    def test_live_core_preserves_other_matchup_survivors_when_top_tier_has_two(self):
        ledger, roster = fixture(4)
        ledger["whole_slate"] = True
        for i in (0, 1):
            ledger["historicalOfficialPbpEvents"][4*i+3]["goalieTarget"] = "low_glove"
        out = invoke(ledger, roster)
        self.assertEqual(len(out["matchup_survivors"]), 4)
        self.assertEqual(len(out["core"]), 4)
        self.assertEqual({p["player_id"] for p in out["core"]}, {"p0","p1","p2","p3"})

    def test_g9_keeps_incomparable_cutoff_unresolved(self):
        ledger, roster = fixture(6)
        # Three players have direct net-entry precedent, and three are backed
        # by a conceded goal on the exact creation route. Neither dimension
        # alone is privileged, so G9 cannot invent four choices.
        for i in range(3):
            ledger["historicalOfficialPbpEvents"][4*i+3]["goalieTarget"] = "low_glove"
        for i in range(3, 6):
            ledger["historicalOfficialPbpEvents"][4*i+2]["delivery"] = "own_rebound"
        out = invoke(ledger, roster)
        self.assertFalse(out["certified"])
        self.assertEqual(out["core"], [])
        self.assertTrue(any(len(r.get("unresolved_boundary", [])) == 6
                            for r in out["gate_trace"]["G9"]["records"]))


if __name__ == "__main__":
    unittest.main()
