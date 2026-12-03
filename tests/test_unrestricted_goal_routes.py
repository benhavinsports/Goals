import json
import runpy
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ENGINE = Path(__file__).parents[1] / "unrestricted" / "unrestricted_blender.py"
V = {"date": "2026-12-03", "published_at": "2026-12-03T16:00:00Z", "source": "fixture"}
DAY = V["date"]


def fixture():
    plays, deployments, roster, goals = [], [], [], []
    for i, action in enumerate(("put_back", "one_timer", "deflection"), 1):
        game_id, team, player_id, goalie = str(i), f"TEAM{i}", str(i + 9), str(i + 99)
        plays.append(dict(V, game_id=game_id, team=team, unit="EV1",
                          start_utc="2026-12-04T00:00:00Z", finishing_role="finisher",
                          action=action, goalie_target="low_glove"))
        deployments.append(dict(V, game_id=game_id, team=team, unit="EV1",
                                player_id=player_id, role="finisher"))
        roster.append(dict(game_id=game_id, team=team, player_id=player_id,
                           player=f"Finisher {i}", goalie=goalie))
        goal = {"type": "goal", "date": "2026-12-01", "gameId": 333,
                "goalZone": "inner_slot", "finishingAction": action, "credited": True}
        goals.extend([dict(goal, shooterId=player_id, goalieId="012",
                           goalieTarget="low_blocker", eventId=i),
                      dict(goal, shooterId="50", goalieId=goalie,
                           goalieTarget="low_glove", eventId=i+10)])
    return dict(as_of="2026-12-03T20:00:00Z", opportunities=plays, deployments=deployments,
                historicalOfficialPbpEvents=goals), roster


class UnrestrictedGoalRouteTests(unittest.TestCase):
    def invoke(self, ledger, roster):
        with tempfile.TemporaryDirectory() as name:
            folder = Path(name)
            (folder / "ledger.json").write_text(json.dumps(ledger))
            (folder / "roster.json").write_text(json.dumps(roster))
            result = subprocess.check_output([sys.executable, str(ENGINE),
                                              str(folder / "ledger.json"),
                                              str(folder / "roster.json"), DAY], text=True)
        return json.loads(result)

    def test_actual_goals_support_diagnostic_but_never_authoritative_core(self):
        out = self.invoke(*fixture())
        self.assertEqual(len(out["diagnostic_core"]), 3)
        self.assertEqual(out["core"], [])
        self.assertFalse(out["certified"])
        self.assertTrue(all(r["current_routes"][0]["goal_route_evidence"]["goalie_concessions"]
                            for r in out["diagnostic_core"]))

    def test_deployment_alone_or_broad_zone_cannot_promote(self):
        ledger, roster = fixture()
        for goal in ledger["historicalOfficialPbpEvents"]:
            goal.pop("goalieTarget")
        out = self.invoke(ledger, roster)
        self.assertEqual(out["diagnostic_core"], [])
        self.assertEqual(out["qualified_count"], 0)
        self.assertEqual(len(out["unresolved_games"]), 3)

    def test_unrelated_action_wrong_target_and_non_goals_cannot_promote(self):
        ledger, roster = fixture()
        goals = ledger["historicalOfficialPbpEvents"]
        goals[1]["finishingAction"] = "snap_shot"
        goals[3]["goalieTarget"] = "high_blocker"
        goals[5]["type"] = "shot-on-goal"
        self.assertEqual(self.invoke(ledger, roster)["qualified_count"], 0)

    def test_same_day_outcome_and_uncredited_goal_cannot_leak(self):
        ledger, roster = fixture()
        goals = ledger["historicalOfficialPbpEvents"]
        goals[1]["date"] = DAY
        goals[3]["credited"] = False
        goals[5]["emptyNet"] = True
        self.assertEqual(self.invoke(ledger, roster)["qualified_count"], 0)

    def test_no_new_rule_changes_frozen_card_grading(self):
        grade = runpy.run_path(str(ENGINE))["grade_core"]
        _, roster = fixture()
        self.assertEqual(grade(roster, ["10", "11", "12"])["grade"], "WIN")
        self.assertEqual(grade(roster, ["10", "11"])["grade"], "LOSS")


if __name__ == "__main__":
    unittest.main()
