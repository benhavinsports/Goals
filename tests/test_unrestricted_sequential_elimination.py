import unittest

from unrestricted.run_g0_g10 import run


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
