"""Regression for stale scouting credit overriding the official scorer."""
import unittest
from nhl_true_blender_engine.player_ledger import build

class LedgerIdentityJoinTest(unittest.TestCase):
    def test_official_goal_never_gets_joined_to_a_stale_scorer_or_goalie(self):
        credited = dict(gameId="2026020509", eventId=76, shooterId=8482874, goalieId=8480313,
                        shooterName="Jacob Melanson", date="2026-12-10", period=1,
                        timeInPeriod="02:17", emptyNet=False, officialShotType="tip-in")
        wrong_scorer = dict(credited, shooterId=8483570, edgeArea="r_point")
        wrong_clock = dict(credited, timeInPeriod="03:17", goalieTarget="glove_side")
        valid = {"gameId": credited["gameId"], "eventId": credited["eventId"],
                 "shooterId": 8482874, "goalieId": 8480313, "date": "2026-12-10",
                 "goalieTarget": "five_hole", "source": "https://www.nhl.com/news/recap"}
        official = {"skaters": {"8482874": [credited]}, "goalies": {"8480313": [credited]}}
        permanent = {"skaters": {"8482874": {"name": "Jacob Melanson"}, "8483570": {"name": "Ben Meyers"}},
                     "goalies": {"8480313": {"name": "Logan Thompson"}}}
        unknown_scorer = {k: v for k, v in wrong_scorer.items() if k != "shooterId"}
        scouting = {"skaters": {"8483570": {"goals": [wrong_scorer, unknown_scorer]}},
                    "goalies": {"8480313": {"concessions": [wrong_scorer, wrong_clock]}}}
        out = build(permanent, {}, scouting, {"annotations": [wrong_scorer, valid]}, official)
        shooter = out["skaters"]["8482874"]["joined_goal_events"][0]
        goalie = out["goalies"]["8480313"]["joined_goal_events"][0]
        self.assertEqual(shooter, goalie)
        self.assertEqual(shooter["shooterId"], 8482874)
        self.assertEqual(shooter["goalieTarget"], "five_hole")
        self.assertNotIn("edgeArea", shooter)
        self.assertFalse(out["skaters"]["8483570"]["joined_goal_events"])
        self.assertEqual(out["skaters"]["8483570"]["scouting"]["goals"], [wrong_scorer, unknown_scorer])

if __name__ == "__main__":
    unittest.main()
