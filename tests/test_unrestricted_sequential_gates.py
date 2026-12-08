import unittest
from datetime import date, timedelta

from unrestricted.run_g0_g10 import run


DAY = "2026-12-03"
AS_OF = "2026-12-03T20:00:00Z"
START = "2026-12-04T00:00:00Z"
ROTOWIRE = "https://www.rotowire.com/daily/nhl/nhl_adv_lineups.php"
NHL_PBP = "https://api-web.nhle.com/v1/gamecenter/test/play-by-play"
EDGE = "https://api-web.nhle.com/v1/edge/test/now"


def edge_profile(pid, kind, zones):
    key = "goals_against" if kind == "GOALIE" else "goals"
    return {
        "player_id": str(pid), "kind": kind, "source": f"{EDGE}/{kind.lower()}/{pid}",
        "published_at": AS_OF, "zones": [
            {"area": area, key: count} for area, count in zones.items()
        ],
    }


def goal(game_id, event_id, shooter, goalie, *, day="2026-11-30",
         hand=None, against=None, origin=None, breakdown=None,
         delivery=None, shot_type="wrist", target=None):
    row = {
        "type": "goal", "credited": True, "emptyNet": False,
        "date": day, "gameId": str(game_id), "eventId": str(event_id),
        "shooterId": str(shooter), "goalieId": str(goalie),
        "officialShotType": shot_type, "source": NHL_PBP,
        "published_at": AS_OF,
    }
    if hand:
        row.update({
            "shooterHandedness": hand,
            "shooterHandednessSource": "https://api-web.nhle.com/v1/player/identity",
            "shooterHandednessPublishedAt": AS_OF,
        })
    if against:
        row["againstTeamId"] = against
    if origin:
        row["opportunityOrigin"] = origin
    if breakdown:
        row["defensiveBreakdown"] = breakdown
    if delivery:
        row["delivery"] = delivery
    if target:
        row["goalieTarget"] = target
        row["finishingAction"] = shot_type
    return row


def fixture():
    players = [f"p{i}" for i in range(10)]
    games = [{
        "game_id": "0", "date": DAY, "start_utc": START,
        "home_team": "HOME", "away_team": "AWAY",
        "home_goalie": "HG", "away_goalie": "AG",
        "home_skater_ids": ["h0"], "away_skater_ids": players,
        "mode": "projected", "confirmed": False,
        "source": "https://rotowire.com/hockey/nhl-lineups.php",
        "published_at": AS_OF,
    }]
    roster = [{
        "game_id": "0", "team": "HOME", "player_id": "h0", "player": "Home Player",
        "goalie": "AG", "shoots": "L", "shoots_source": "https://api-web.nhle.com/v1/player/identity",
        "shoots_published_at": AS_OF, "mode": "projected", "confirmed": False,
        "source": "https://rotowire.com/hockey/nhl-lineups.php", "published_at": AS_OF,
        "projected_units": ["EV:F1"], "projected_unit": "EV:F1",
        "unit_source": ROTOWIRE, "unit_published_at": AS_OF,
        "unit_source_by_unit": {"EV:F1": ROTOWIRE},
        "unit_published_at_by_unit": {"EV:F1": AS_OF},
        "deployment_source": ROTOWIRE, "deployment_source_published_at": AS_OF,
        "deployment_source_complete": True,
    }]
    for pid in players:
        hand = "R" if pid == "p4" else "L"
        units = [] if pid == "p6" else ["EV:F1"]
        roster.append({
            "game_id": "0", "team": "AWAY", "player_id": pid, "player": f"Player {pid}",
            "goalie": "HG", "shoots": hand,
            "shoots_source": "https://api-web.nhle.com/v1/player/identity",
            "shoots_published_at": AS_OF, "mode": "projected", "confirmed": False,
            "source": "https://rotowire.com/hockey/nhl-lineups.php", "published_at": AS_OF,
            "projected_units": units, "projected_unit": units[0] if units else None,
            "unit_source": ROTOWIRE if units else None,
            "unit_published_at": AS_OF if units else None,
            "unit_source_by_unit": {"EV:F1": ROTOWIRE} if units else {},
            "unit_published_at_by_unit": {"EV:F1": AS_OF} if units else {},
            "deployment_source": ROTOWIRE, "deployment_source_published_at": AS_OF,
            "deployment_source_complete": True,
        })

    goalie_events = [
        goal("goalie-history", 1, "opponent-a", "HG", hand="L",
             against="HOME", shot_type="wrist", target="slot"),
        goal("goalie-history", 2, "opponent-b", "HG", hand="L",
             against="HOME", shot_type="wrist", target="slot"),
    ]
    # This is a separate opponent-defense concession, not a G0 target-goalie event.
    defense_event = goal("defense-history", 3, "opponent-c", "OTHER_GOALIE",
                         against="HOME", origin="recovery", breakdown="lost_mark")
    own_events = []
    opportunities = []
    deployments = []
    for i, pid in enumerate(players):
        old = pid == "p9"
        own_events.append(goal(
            f"own-{pid}", 10+i, pid, "OTHER_GOALIE",
            day="2026-11-01" if old else "2026-11-30",
            delivery="own_rebound" if pid != "p8" else "own_rebound",
            origin="recovery", shot_type="wrist",
        ))
        if pid == "p6":
            continue
        origin = "rush" if pid == "p7" else "recovery"
        creation = "rush" if pid == "p8" else "own_rebound"
        setup_role = "setup" if pid == "p8" else None
        opportunities.append({
            "game_id": "0", "team": "AWAY", "unit": "EV:F1",
            "start_utc": START, "date": DAY, "mode": "projected", "confirmed": False,
            "finishing_role": "finisher", "action": "wrist", "goalie_target": None,
            "creation": creation, "opportunity_origin": origin,
            "defensive_breakdown": "lost_mark", "source": NHL_PBP,
            "published_at": AS_OF, "deployment_source": ROTOWIRE,
            "historical_goal_reference": {
                "gameId": f"own-{pid}", "eventId": str(10+i), "scorerId": pid,
            },
            "setup_role": setup_role, "setup_player_ids": [],
            "role_projection_method": "HISTORICAL_CREDITED_GOAL_CHAIN_JOINED_TO_DATED_PROJECTED_LINE_UNIT",
        })
        deployments.append({
            "game_id": "0", "team": "AWAY", "unit": "EV:F1",
            "player_id": pid, "role": "finisher", "date": DAY, "mode": "projected",
            "confirmed": False, "source": ROTOWIRE, "published_at": AS_OF,
            "role_projection_method": "HISTORICAL_CREDITED_GOAL_CHAIN_JOINED_TO_DATED_PROJECTED_LINE_UNIT",
        })

    skater_profiles = {}
    for pid in players:
        if pid == "p3":
            zones = {"slot": 0, "rightWing": 0}
        elif pid == "p5":
            zones = {"leftWing": 2, "slot": 0}
        else:
            zones = {"slot": 2, "rightWing": 0}
        skater_profiles[pid] = edge_profile(pid, "SKATER", zones)

    ledger = {
        "date": DAY, "mode": "projected", "as_of": AS_OF, "whole_slate": False,
        "slate": {"date": DAY, "game_ids": ["0"], "source": "https://nhl.com/schedule",
                  "published_at": AS_OF},
        "games": games,
        "historicalOfficialPbpEvents": goalie_events + [defense_event] + own_events,
        "opportunities": opportunities, "deployments": deployments,
        "edge_goalie_profiles": {
            "HG": edge_profile("HG", "GOALIE", {"slot": 4, "rightWing": 1, "leftWing": 0}),
            "AG": edge_profile("AG", "GOALIE", {"slot": 1, "rightWing": 1, "leftWing": 0}),
        },
        "edge_skater_profiles": skater_profiles,
    }
    return ledger, roster


class SequentialGateExecutionTests(unittest.TestCase):
    def test_each_gate_receives_only_previous_gate_passers(self):
        ledger, roster = fixture()
        result = run(ledger, roster, DAY)
        trace = result["gate_trace"]
        self.assertEqual(len(trace["G2"]["records"]), 10)
        self.assertEqual(len(trace["G3"]["records"]), 9)  # p3 eliminated at G2
        self.assertEqual(len(trace["G4"]["records"]), 8)  # p4 eliminated at G3
        self.assertEqual(len(trace["G5"]["records"]), 7)  # p5 eliminated at G4
        self.assertEqual(len(trace["G6"]["records"]), 6)  # p6 eliminated at G5
        self.assertEqual(len(trace["G7"]["records"]), 5)  # p7 pending at G6
        self.assertEqual(len(trace["G8"]["records"]), 4)  # p8 pending at G7
        self.assertEqual(result["gate_progression"]["G2"]["eliminated"], 1)
        self.assertEqual(result["gate_progression"]["G3"]["eliminated"], 1)
        self.assertEqual(result["gate_progression"]["G4"]["eliminated"], 1)
        self.assertEqual(result["gate_progression"]["G5"]["eliminated"], 1)
        self.assertEqual(result["gate_progression"]["G6"]["pending"], 1)
        self.assertEqual(result["gate_progression"]["G7"]["pending"], 1)
        self.assertEqual(result["gate_progression"]["G8"]["pending"], 1)
        self.assertEqual({p["player_id"] for p in result["evaluated"]}, {"p0", "p1", "p2"})
        self.assertEqual({p["player_id"] for p in result["core"]}, {"p0", "p1", "p2"})
        self.assertFalse(result["certified"])  # unresolved research is not hidden

    def test_missing_edge_profile_is_pending_not_eliminated_or_forwarded(self):
        ledger, roster = fixture()
        del ledger["edge_skater_profiles"]["p0"]
        result = run(ledger, roster, DAY)
        g2 = next(row for row in result["gate_trace"]["G2"]["records"]
                  if row["player_id"] == "p0")
        self.assertEqual(g2["decision"], "PENDING")
        self.assertFalse(g2["eliminated"])
        self.assertFalse(any(row["player_id"] == "p0"
                             for row in result["gate_trace"]["G3"]["records"]))
        self.assertTrue(any(row["gate"] == "G2" and row["player_id"] == "p0"
                            for row in result["pending_research"]))

    def test_g4_matches_independent_scorer_and_goalie_profiles_not_head_to_head(self):
        ledger, roster = fixture()
        result = run(ledger, roster, DAY)
        g4 = next(row for row in result["gate_trace"]["G4"]["records"]
                  if row["player_id"] == "p0")
        self.assertEqual(g4["decision"], "PASS")
        own = next(e for e in ledger["historicalOfficialPbpEvents"]
                   if e["shooterId"] == "p0")
        target_goalie = next(e for e in ledger["historicalOfficialPbpEvents"]
                             if e["goalieId"] == "HG")
        self.assertNotEqual(own["goalieId"], target_goalie["goalieId"])
        self.assertEqual(g4["aligned_goal_zones"], ["slot"])

    def test_g0_is_goalie_only_and_uses_actual_goals_against_by_area(self):
        ledger, roster = fixture()
        result = run(ledger, roster, DAY)
        g0 = result["gate_trace"]["G0"]["records"][0]
        self.assertEqual(g0["attacking_side"], "away")
        self.assertEqual(g0["target_goalie"], "HG")
        self.assertTrue(g0["no_team_defense_comparison_at_G0"])
        self.assertIn("goalie_only_vulnerability", g0)
        self.assertNotIn("opponent_vulnerability", g0)

    def test_g9_does_not_use_recent_goal_date_as_a_tiebreak(self):
        ledger, roster = fixture()
        # Add two more fully supported players with identical gate evidence.
        for i, pid in enumerate(("p10", "p11")):
            ledger["games"][0]["away_skater_ids"].append(pid)
            roster.append({
                "game_id": "0", "team": "AWAY", "player_id": pid, "player": f"Player {pid}",
                "goalie": "HG", "shoots": "L",
                "shoots_source": "https://api-web.nhle.com/v1/player/identity",
                "shoots_published_at": AS_OF, "mode": "projected", "confirmed": False,
                "source": "https://rotowire.com/hockey/nhl-lineups.php", "published_at": AS_OF,
                "projected_units": ["EV:F1"], "projected_unit": "EV:F1",
                "unit_source": ROTOWIRE, "unit_published_at": AS_OF,
                "unit_source_by_unit": {"EV:F1": ROTOWIRE},
                "unit_published_at_by_unit": {"EV:F1": AS_OF},
                "deployment_source": ROTOWIRE, "deployment_source_published_at": AS_OF,
                "deployment_source_complete": True,
            })
            ledger["edge_skater_profiles"][pid] = edge_profile(pid, "SKATER", {"slot": 1})
            gid = f"own-{pid}"
            ledger["historicalOfficialPbpEvents"].append(
                goal(gid, 30+i, pid, "OTHER_GOALIE", day="2026-11-20" if i == 0 else "2026-11-30",
                     delivery="own_rebound", origin="recovery")
            )
            ledger["opportunities"].append({
                "game_id": "0", "team": "AWAY", "unit": "EV:F1",
                "start_utc": START, "date": DAY, "mode": "projected", "confirmed": False,
                "finishing_role": "finisher", "action": "wrist", "creation": "own_rebound",
                "opportunity_origin": "recovery", "defensive_breakdown": "lost_mark",
                "source": NHL_PBP, "published_at": AS_OF, "deployment_source": ROTOWIRE,
                "historical_goal_reference": {"gameId": gid, "eventId": str(30+i), "scorerId": pid},
                "setup_role": None, "setup_player_ids": [],
                "role_projection_method": "HISTORICAL_CREDITED_GOAL_CHAIN_JOINED_TO_DATED_PROJECTED_LINE_UNIT",
            })
            ledger["deployments"].append({
                "game_id": "0", "team": "AWAY", "unit": "EV:F1", "player_id": pid,
                "role": "finisher", "date": DAY, "mode": "projected", "confirmed": False,
                "source": ROTOWIRE, "published_at": AS_OF,
                "role_projection_method": "HISTORICAL_CREDITED_GOAL_CHAIN_JOINED_TO_DATED_PROJECTED_LINE_UNIT",
            })
        result = run(ledger, roster, DAY)
        self.assertEqual(result["gate_trace"]["G9"]["records"][0]["resolved"], False)
        self.assertTrue(any("unresolved_boundary" in row
                            for row in result["gate_trace"]["G9"]["records"]))
        self.assertEqual(result["core"], [])

if __name__ == "__main__":
    unittest.main()
