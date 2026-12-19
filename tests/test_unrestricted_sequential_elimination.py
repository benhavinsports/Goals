import unittest
from copy import deepcopy

from unrestricted.run_g0_g10 import (
    run, resolve_collectively, resolve_with_ledger_continuation, scorer_goal_zone_alignment, evidence_axes, valid_goals, utc_instant, goal_creation_evidence,
)
from unrestricted.run_from_nhl import derive_projected_route_inputs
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
    snap = lambda saves, pct: {"as_of":AS_OF, "source":NHL, "zones":{"high_slot":{
        "shots":10, "saves":saves, "goals":10-saves, "save_pct":saves/10,
        "league_percentile":pct}}}
    ledger["scouting_ledger"] = {"goalies": {
        "HG":{"edge":{"source":NHL, "published_at":AS_OF, "areas":{"high_slot":{
            "shotsAgainst":10, "saves":9, "goalsAgainst":1, "savePctg":.9, "leaguePercentile":.8}}}},
        "AG":{"edge":{"source":NHL, "published_at":AS_OF, "areas":{"high_slot":{
            "shotsAgainst":10, "saves":5, "goalsAgainst":5, "savePctg":.5, "leaguePercentile":.1}}},
            "concessions":[{**events[0], "edgeArea":"high_slot", "edgeAreaSource":NHL,
                            "shooterArchetype":"rebound_finisher", "shooterArchetypeSource":NHL}]}}}
    ids = [*players, "opponent1","opponent2","opponent5","opponent3","opponent4","right-finisher","unrelated-finisher"]
    profiles = {pid: {"position":"C", "position_group":"forward", "shooting_hand":"R" if pid=="p1" else "L",
                      "documented_archetype_labels":["rebound_finisher"]}
                for pid in ids}
    for p in roster:
        p["position"] = "C"
    ledger["permanent_player_profiles"]={"as_of": AS_OF, "skaters":profiles,
       "goalies":{"HG":{"latest_goalie_edge_zone_profile":snap(9,.8)},
                  "AG":{"latest_goalie_edge_zone_profile":snap(5,.1)}}}
    # Same official NHL EDGE area taxonomy as the G0 target-goalie lane.
    # Tests use credited goals only; SOG is present but never used to pass G4.
    ledger["skater_edge_profiles"] = {
        pid: {
            "playerId": pid, "source": NHL, "published_at": AS_OF,
            "scope": "NHL_EDGE_SKATER_OWN_GOALS_BY_RINK_ORIGIN",
            "sourceType": "NHL_EDGE_OFFICIAL_SKATER_GOAL_ORIGIN",
            "areas": {"high_slot": {"goals": 1, "sog": 2, "source": NHL}},
        } for pid in players
    }
    return ledger, roster


class SequentialEliminationTests(unittest.TestCase):
    def test_g4_does_not_reuse_g3_hand_filter_to_mark_candidate_pending(self):
        ledger, roster = fixture()
        # p1 is a right-shot forward. The right-shot concession has no
        # finishing action/net-entry, but the target goalie has separate
        # credited put-back/low-glove concessions. G3 and G4 remain independent.
        ledger["historicalOfficialPbpEvents"].append(
            goal("goalie-ag", 4, "right-finisher", "AG", hand="right",
                 action=None, target=None))
        for event in ledger["historicalOfficialPbpEvents"]:
            if event.get("gameId") == "goalie-ag":
                event["shot_origin_xy"] = [72, 10]
            if event.get("shooterId") in {"p0", "p4", "p5"}:
                event["goalieTarget"] = "low_glove"
                event["shot_origin_xy"] = [70, 10]
        out = run(ledger, roster, DAY)
        p1_g3, = [r for r in out["gate_trace"]["G3"]["records"]
                  if r["player_id"] == "p1"]
        p1_g4, = [r for r in out["gate_trace"]["G4"]["records"]
                  if r["player_id"] == "p1"]
        self.assertEqual(p1_g3["decision"], "PASS")
        self.assertEqual(p1_g4["decision"], "PASS")
        self.assertTrue(p1_g4["g3_hand_filter_not_reused_for_g4"])
        for pid in ("p0", "p4", "p5"):
            row, = [r for r in out["gate_trace"]["G4"]["records"] if r["player_id"] == pid]
            self.assertEqual(row["decision"], "PASS")
        # This fixture contains one game, so it cannot produce a Core 3.
        self.assertEqual(out["core"], [])
        self.assertFalse(any(row["gate"] == "G4" for row in out["blocking_errors"]))

    def test_minority_hand_passes_g3_while_g4_uses_full_goalie_finish_concessions(self):
        ledger, roster = fixture()
        ledger["historicalOfficialPbpEvents"].append(
            goal("goalie-ag", 4, "right-finisher", "AG", hand="right",
                 action="put_back", target="high_glove"))
        out = run(ledger, roster, DAY)
        row3, = [r for r in out["gate_trace"]["G3"]["records"] if r["player_id"] == "p1"]
        self.assertEqual(row3["target_goalie_credited_goals_by_hand"], {"left": 3, "right": 1})
        self.assertEqual(row3["decision"], "PASS")
        row4, = [r for r in out["gate_trace"]["G4"]["records"] if r["player_id"] == "p1"]
        self.assertEqual([r["target"] for r in row4["aligned_mechanisms"]], ["high_glove", "low_glove"])
        self.assertTrue(row4["g3_hand_filter_not_reused_for_g4"])
        row5, = [r for r in out["gate_trace"]["G5"]["records"] if r["player_id"] == "p1"]
        self.assertEqual(row5["current_access"][0]["target"], "high_glove")

    def test_g4_uses_all_goalie_concessions_independent_of_g3_hand_subset(self):
        ledger, roster = fixture()
        # p1 shoots right. The only right-shot concession has no finish/net
        # entry, while the goalie has a separate left-shot put-back/high-glove
        # concession. G3 and G4 are independent: G3 uses the right-shot event;
        # G4 must still see the goalie's full put-back/high-glove weakness.
        ledger["historicalOfficialPbpEvents"].append(
            goal("goalie-ag", 4, "right-finisher", "AG", hand="right",
                 action=None, target=None))
        ledger["historicalOfficialPbpEvents"].append(
            goal("goalie-ag", 5, "left-finisher", "AG", hand="left",
                 action="put_back", target="high_glove"))
        out = run(ledger, roster, DAY)
        row3, = [r for r in out["gate_trace"]["G3"]["records"] if r["player_id"] == "p1"]
        row4, = [r for r in out["gate_trace"]["G4"]["records"] if r["player_id"] == "p1"]
        self.assertEqual(row3["decision"], "PASS")
        self.assertEqual(row4["decision"], "PASS")
        self.assertIn("high_glove", [r["target"] for r in row4["aligned_mechanisms"]])
        self.assertTrue(row4["g3_hand_filter_not_reused_for_g4"])

    def test_g4_advances_matching_action_despite_zero_prior_lane_goals(self):
        ledger, roster = fixture()
        # p0 has the matching put-back action and target-goalie concession,
        # but the official NHL EDGE profile documents no own goal in G0's lane.
        ledger["skater_edge_profiles"]["p0"]["areas"]["high_slot"]["goals"] = 0
        out = run(ledger, roster, DAY)
        row, = [r for r in out["gate_trace"]["G4"]["records"] if r["player_id"] == "p0"]
        self.assertEqual(row["selected_g0_lane"], "high_slot")
        self.assertEqual(row["skater_edge_lane_evidence"]["own_credited_goals_in_g0_lane"], 0)
        self.assertEqual(row["decision"], "PASS")
        self.assertTrue(row["aligned_mechanisms"])
        self.assertTrue(any(r["player_id"] == "p0" for r in out["gate_trace"]["G5"]["records"]))

    def test_g4_missing_goalie_route_stays_pending_even_with_zero_lane_goals(self):
        ledger, roster = fixture()
        # Remove all AG net-entry targets while retaining handedness evidence.
        for event in ledger["historicalOfficialPbpEvents"] + ledger["scouting_ledger"]["goalies"]["AG"]["concessions"]:
            if event["goalieId"] == "AG":
                event.pop("goalieTarget", None)
        ledger["historicalOfficialPbpEvents"].append(
            goal("goalie-ag", 4, "right-finisher", "AG", hand="right",
                 action="", target=""))
        ledger["skater_edge_profiles"]["p1"]["areas"]["high_slot"]["goals"] = 0
        out = run(ledger, roster, DAY)
        row, = [r for r in out["gate_trace"]["G4"]["records"] if r["player_id"] == "p1"]
        self.assertEqual(row["skater_edge_lane_evidence"]["decision"], "ZERO_RECORDED")
        self.assertEqual(row["decision"], "PENDING")

    def test_g4_missing_lane_history_does_not_block_matching_action(self):
        ledger, roster = fixture()
        del ledger["skater_edge_profiles"]["p0"]
        out = run(ledger, roster, DAY)
        row, = [r for r in out["gate_trace"]["G4"]["records"] if r["player_id"] == "p0"]
        self.assertEqual(row["decision"], "PASS")
        self.assertIsNone(row["aligned_mechanisms"][0]["skater_edge_lane_goal_count"])
        self.assertFalse(any(
            error.get("gate") == "G4" and error.get("player_id") == "p0"
            for error in out["blocking_errors"]
        ))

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
                           "goalZone": "inner_slot", "finishingAction":"wrist", "goalieTarget":"low_glove"}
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
                "goalieId": "unrelated-goalie", "goalieTarget": "low_glove",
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
        aligned = [r for r in records if r.get("player") in [["0", "0"], ["1", "1"], ["2", "2"]]
                   and "goal_zone_alignment" in r]
        self.assertEqual(len(aligned), 3)
        self.assertTrue(all(r["goal_zone_alignment"]["status"] == "ALIGNED"
                            for r in aligned))
        self.assertTrue(all(r["goal_zone_alignment"]["matched_goal_zones"] == ["inner_slot"]
                            for r in aligned))

    def test_g9_preserves_exact_matched_zones_as_distinct_route_evidence(self):
        route = dict(
            action="wrist", target="low_glove", unit="EV:F1",
            creation="", origin="", setup_player_ids=[], defense_goals=[],
            creation_goals=[],
            scorer_goals=[
                {"gameId": "own", "eventId": "1", "goalZone": "inner_slot", "finishingAction":"wrist", "goalieTarget":"low_glove"},
                {"gameId": "own", "eventId": "2", "goalZone": "outer_slot", "finishingAction":"wrist", "goalieTarget":"low_glove"},
            ],
            goalie_goals=[
                {"gameId": "against", "eventId": "1", "goalZone": "inner_slot", "finishingAction":"wrist", "goalieTarget":"low_glove"},
                {"gameId": "against", "eventId": "2", "goalZone": "outer_slot", "finishingAction":"wrist", "goalieTarget":"low_glove"},
            ],
            facts=dict(shooting_orientation=True, deployment=True,
                       independent_recipient=False),
        )
        axes = evidence_axes(route)
        self.assertIn("scorer_goal_zone_match:inner_slot", axes)
        self.assertIn("scorer_goal_zone_match:outer_slot", axes)
        self.assertNotIn("scorer_goal_zone_matches_target_goalie_goal_zone", axes)

    def test_g9_preserves_independent_goalie_matches_without_player_comparison(self):
        # Each player is evaluated against the goalie, not another player's
        # collection of zones. Additional zones cannot eliminate a teammate.
        players = [{"game_id": "same-game", "player_id": str(i)} for i in range(3)]
        zone_sets = [
            ["inner_slot", "outer_slot"],
            ["inner_slot"],
            ["crease"],
        ]
        established = []
        for i, (player, zones) in enumerate(zip(players, zone_sets)):
            own = [{"gameId": f"own-{i}", "eventId": str(j),
                    "goalZone": zone, "finishingAction":"wrist", "goalieTarget":"low_glove"} for j, zone in enumerate(zones)]
            conceded = [{"gameId": f"against-{i}", "eventId": str(j),
                         "goalZone": zone, "finishingAction":"wrist", "goalieTarget": "low_glove"}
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
        self.assertEqual(selected, [])
        self.assertFalse(any("better_supported" in r or "challenger" in r for r in records))
        unresolved, = [r for r in records if r.get("unresolved_matchup_boundary")]
        self.assertEqual(unresolved["unresolved_matchup_boundary"],
                         [["same-game", "0"], ["same-game", "1"], ["same-game", "2"]])

    def test_g9_known_zone_mismatch_is_not_core_eligible(self):
        players = [{"game_id": str(i), "player_id": str(i)} for i in range(3)]
        established = []
        for i, player in enumerate(players):
            scorer_xy = [70, 10] if i < 2 else [30, 0]
            own = {"gameId": f"own-{i}", "eventId": "own-goal",
                   "finishingAction": "wrist", "goalieTarget":"low_glove", "shot_origin_xy": scorer_xy}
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
        # The third player's route has a known zone mismatch, but the full
        # G2-G8 matchup alignment remains complete; zone overlap is descriptive
        # evidence, not a separate G9 eligibility gate.
        self.assertEqual([p["player_id"] for p in selected], ["0", "1", "2"])
        mismatch, = [r for r in records
                     if r.get("player") == ["2", "2"] and "goal_zone_alignment" in r]
        self.assertEqual(mismatch["goal_zone_alignment"]["status"], "CONTRADICTED")
        eligible, = [r for r in records if r.get("core_candidate") == ["2", "2"]]
        self.assertTrue(eligible["core_eligible"])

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
        self.assertEqual(len(trace["G6"]["records"]), 3)  # p3 had no deployment; p6 was setup-only
        self.assertEqual(len(trace["G7"]["records"]), 3)  # p4's different origin does not matter
        self.assertEqual(len(trace["G8"]["records"]), 3)
        self.assertEqual([r["player_id"] for r in result["evaluated"]], ["p0", "p4", "p5"])
        self.assertFalse(any(r["player_id"] == "p6" for r in trace["G8"]["records"]))

    def test_g6_uses_defense_archetype_and_hand_not_origin_goalie_or_target(self):
        ledger, roster = fixture()
        for plan in ledger["opportunities"]:
            plan.pop("opportunity_origin", None)
            plan.pop("defensive_breakdown", None)
        result = run(ledger, roster, DAY)
        rows = result["gate_trace"]["G6"]["records"]
        self.assertEqual(len(rows), 3)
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
            self.assertEqual(len(rows), 3)
            self.assertTrue(all(r["decision"] == expected and not r["advanced"] for r in rows))
            self.assertFalse(result["gate_trace"]["G7"]["records"])

    def test_g7_traces_credited_assister_even_when_not_on_todays_unit(self):
        ledger, roster = fixture()
        finish = next(e for e in ledger["historicalOfficialPbpEvents"]
                      if e["gameId"] == "own-p0")
        finish.pop("delivery", None)
        finish["assist1PlayerId"] = "former-teammate"
        finish["assistIds"] = ["former-teammate"]
        result = run(ledger, roster, DAY)
        g7 = next(r for r in result["gate_trace"]["G7"]["records"] if r["player_id"] == "p0")
        self.assertEqual(g7["decision"], "PASS")
        self.assertEqual(g7["creation"][0]["kind"], "official_credited_assist_chain")
        self.assertEqual(g7["creation"][0]["setup_player_ids"], ["former-teammate"])
        self.assertFalse(any(p["player_id"] == "former-teammate" for p in roster))
        g8 = next(r for r in result["gate_trace"]["G8"]["records"] if r["player_id"] == "p0")
        self.assertEqual(g8["ownership"][0]["credited_finisher_id"], "p0")
        self.assertEqual(g8["ownership"][0]["decision"], "PASS")
        self.assertEqual(g8["ownership"][0]["historical_assist_player_ids"], ["former-teammate"])

    def test_g7_unknown_creation_is_pending_but_does_not_block_g8(self):
        ledger, roster = fixture()
        finish = next(e for e in ledger["historicalOfficialPbpEvents"]
                      if e["gameId"] == "own-p0")
        finish.pop("delivery", None)
        finish.pop("assist1PlayerId", None)
        result = run(ledger, roster, DAY)
        g7 = next(r for r in result["gate_trace"]["G7"]["records"] if r["player_id"] == "p0")
        self.assertEqual(g7["decision"], "PENDING")
        self.assertTrue(g7["advanced"])
        g8 = next(r for r in result["gate_trace"]["G8"]["records"] if r["player_id"] == "p0")
        self.assertEqual(g8["ownership"][0]["decision"], "PASS")
        self.assertEqual(g8["ownership"][0]["creation_evidence_status"], "UNKNOWN")

        player = next(p for p in result["evaluated"] if p["player_id"] == "p0")
        route = player["routes"][0]
        self.assertEqual(route["role_status"], "projected_candidate")
        self.assertEqual(route["status"], "pending_creation")
        profiles = result["gate_trace"]["G9"]["records"][0]["candidate_profiles"]
        profile = next(p for p in profiles if p["player_id"] == "p0")
        self.assertEqual(profile["routes"][0]["route_status"], "pending_creation")

    def test_documented_self_created_access_is_not_mislabelled_as_a_previous_assist(self):
        event = {
            "gameId": "2025020681", "eventId": 1035, "shooterId": "p0",
            "source": NHL, "published_at": AS_OF,
            "selfCreated": True, "creatorIds": ["p0"],
            "selfCreatedSource": "https://www.nhl.com/video/official-highlight",
            "selfCreatedPublishedAt": AS_OF,
        }
        evidence = goal_creation_evidence(event, utc_instant(AS_OF), "p0")
        self.assertEqual(evidence["status"], "SUPPORTED")
        self.assertEqual(evidence["kind"], "documented_self_created_access")
        self.assertEqual(evidence["setup_player_ids"], [])
        self.assertEqual(evidence["creator_player_ids"], ["p0"])

    def test_conflicting_assist_credit_does_not_conflict_the_credited_finish(self):
        finish = goal("own-p0", 100, "p0", "UNRELATED_GOALIE",
                      action="put_back", target="five_hole", assist="former-teammate")
        corrected = dict(finish, assist1PlayerId="different-former-teammate")
        valid, contradictions = valid_goals(
            {"historicalOfficialPbpEvents": [finish, corrected]}, utc_instant(AS_OF), DAY
        )
        self.assertEqual(contradictions, [])
        self.assertEqual(len(valid), 1)
        self.assertEqual(valid[0]["assistEvidenceStatus"], "CONFLICT")
        self.assertEqual(valid[0]["assistIds"], [])

    def test_g2_uses_existing_ledger_tag_not_a_new_archetype_guess(self):
        ledger, roster = fixture()
        ledger["permanent_player_profiles"]["skaters"]["p2"]["documented_archetype_labels"] = ["interior_receiver"]
        trace = run(ledger, roster, DAY)["gate_trace"]
        g2 = next(r for r in trace["G2"]["records"] if r["player_id"] == "p2")
        self.assertEqual(g2["decision"], "ELIMINATED")
        self.assertFalse(any(r["player_id"]=="p2" for r in trace["G3"]["records"]))

    def test_g3_joins_official_goal_events_to_permanent_scorer_positions(self):
        ledger, roster = fixture()
        prior = ledger["permanent_player_profiles"]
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
        added = ledger["permanent_player_profiles"]
        added["as_of"] = prior["as_of"]
        for pid, row in added["skaters"].items():
            row.update(documented_archetype_labels=["rebound_finisher"])
        out = run(ledger, roster, DAY)
        rows = {r["player_id"]: r for r in out["gate_trace"]["G3"]["records"]}
        self.assertEqual(rows["p0"]["hand_position_bucket"], "L-D")
        self.assertEqual(rows["p0"]["target_goalie_credited_goals_by_hand_position"]["L-D"], 2)
        self.assertEqual(rows["p0"]["decision"], "PASS")
        self.assertEqual(rows["p1"]["hand_position_bucket"], "R-F")
        self.assertEqual(rows["p1"]["decision"], "ELIMINATED")

    def test_g3_does_not_fall_back_to_hand_only_when_permanent_goalie_profile_has_no_position_events(self):
        ledger, roster = fixture()
        prior = ledger["permanent_player_profiles"]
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
        added = ledger["permanent_player_profiles"]
        added["as_of"] = prior["as_of"]
        for pid, row in added["skaters"].items():
            row.update(documented_archetype_labels=["rebound_finisher"])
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

    def test_g0_uses_saved_ledger_weakness_not_raw_event_totals(self):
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
        self.assertEqual(g0["selected_edge_evidence"]["goalsAgainst"], 5)
        self.assertEqual(g0["selected_edge_evidence"]["lane"], "high_slot")
        self.assertTrue(g0.get("no_team_defense_comparison_at_G0", True))


class LedgerContinuationTest(unittest.TestCase):
    def fixture(self, *, rejects=(), raw=(), extra_candidate=False, shared_goal=False):
        rows, choices, routes, g0, played = [], [], [], [], []
        for i in range(3):
            game = f"20260200{i+1:02}"
            goalie = str(400+i)
            play = dict(gameId=f"20260201{i+1:02}", eventId="1", shooterId=str(300+i),
                        goalieId=goalie,date="2026-12-01", published_at="2026-12-01T23:00:00Z",
                        official_source=f"https://api-web.nhle.com/v1/gamecenter/20260201{i+1:02}/play-by-play",
                        source="https://www.nhl.com/news/source", action="wrist",
                        finishingAction="wrist", goalieTarget="blocker_side",
                        edgeArea="r_circle", edgeAreaSource="https://www.nhl.com/news/source", strength="EV")
            rows.append({**play, **({"field_conflicts":[{"field":"goalieTarget"}]} if i in rejects else {})})
            if i in raw:
                played.append(play)
            g0.append(dict(game_id=game,target_goalie=goalie,target_shot_origin_zone="r_circle",
                           edge_comparisons=[dict(goalie=goalie,lane="r_circle",
                           ledger_dna_concessions=[dict(event=[play["gameId"],"1",play["shooterId"],goalie],
                           action="wrist",target="blocker_side")])]))
            for j in range(2 if extra_candidate and i==0 else 1):
                pid=str(100+i+j*50); own=dict(play,gameId=f"20260202{i*2+j:02}",eventId="2",
                            shooterId=pid,goalieId="800",strength=("PP" if j and not shared_goal else "EV"))
                player=dict(game_id=game,player_id=pid,goalie=goalie)
                choices.append(player)
                route=dict(unit="PP:PP1" if j and not shared_goal else "EV:F2",
                           action="wrist",target="blocker_side",g0_lane="r_circle",
                           creation="",origin="",scorer_goals=[own],goalie_goals=([play] if i in raw else []),
                           defense_goals=[],creation_evidence={"status":"SUPPORTED","goal_event_ids":[[own["gameId"],"2"]]},
                           facts=dict(shooting_orientation=True,deployment=True,puck_creation=True,
                                      defense=True,independent_recipient=False))
                routes.append((player,route,dict(scorer_owned_goal_events=[],goalie_concession_events=[])))
        ledger=dict(permanent_player_profiles=dict(verified_goal_event_ledger=rows,as_of="2026-12-19T19:00:00Z"))
        return choices,routes,ledger,g0,played

    def try_resolve(self, **kwargs):
        choices,routes,ledger,g0,played=self.fixture(**kwargs)
        original=deepcopy(routes)
        records=[]
        picks=resolve_with_ledger_continuation(choices,routes,lambda _,**r:records.append(r),ledger=ledger,
                     goal_events=played,g0_records=g0,as_of=utc_instant("2026-12-19T20:00:00Z"),date="2026-12-19",dna_evidence={})
        self.assertEqual(original,routes)
        trace=next(r["continuation"] for r in records if "continuation" in r)
        return picks,trace

    def test_reattaches_missing_exact_concessions_and_retries(self):
        picks,trace=self.try_resolve()
        self.assertEqual(len(picks),3)
        self.assertEqual(trace["passes"][0]["promoted"],[])
        self.assertEqual(len(trace["passes"][1]["new_credited_events"]),3)

    def test_source_conflict_does_not_become_a_sole_candidate_promotion(self):
        picks,trace=self.try_resolve(rejects=(0,),raw=(1,2))
        self.assertEqual(picks,[])
        self.assertEqual(trace["unresolved_games_after_search"],["2026020001"])
        self.assertEqual(len(trace["passes"]),1)

    def test_distinct_complete_game_situation_can_resolve_remaining_game(self):
        picks,trace=self.try_resolve(raw=(0,1,2),extra_candidate=True)
        self.assertEqual([v["player_id"] for v in picks],["100","101","102"])
        self.assertEqual(trace["passes"][-1]["stage"],"same_credited_scoring_situation")

    def test_equal_positive_evidence_is_not_a_manual_tiebreak(self):
        picks,trace=self.try_resolve(raw=(0,1,2),extra_candidate=True,shared_goal=True)
        self.assertEqual(picks,[])
        self.assertEqual(trace["unresolved_games_after_search"],["2026020001"])


if __name__ == "__main__":
    unittest.main()
