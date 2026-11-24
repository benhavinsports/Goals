"""G16 to G17 original-gate handoff: distinct other games and qualified finishers."""
import unittest
from unittest.mock import patch
from nhl_true_blender_engine.engine import g16_cross_game_finalists


class G16OriginalGameIdentityHandoff(unittest.TestCase):
    @staticmethod
    def case(items, origins, statuses=None):
        # Inject only valid *source-shaped*, independently G0/G9-reviewed
        # route observations. The G16 comparison implementation is real.
        statuses=statuses or ["PROJECTED"]*len(items)
        receipts=[{
            "gameId":str(gid), "playerId":str(pid),
            "player":str(pid), "routeZone":zone,
            "goalieStatus":statuses[i],
            "deploymentStatus":statuses[i],
            "goalieProfileSourceUrl":"https://api-web.nhle.com/v1/edge/goalie/x",
            "defensiveCoverageSourceUrl":"https://api-web.nhle.com/v1/gamecenter/x",
        } for i,(gid,pid,zone) in enumerate(items)]
        # _route_vector normally consumes independently sourced G0/G9
        # quantities. These are exact structurally valid vector values.
        vectors=[(
            "NHL_EDGE_LEAGUE_SAVEPCTG_PERCENTILE|G9_OFFICIAL_GOALS_CONCEDED_PER_GAME",
            1-(0.85 if i==0 else 0.10),
            {"G9_OFFICIAL_GOALS_CONCEDED_PER_GAME":0.2 if i==0 else 0.8},
            1 if i==0 else 2, 1 if i==0 else 2,
            {"NHL_EDGE_LEAGUE_SAVEPCTG_PERCENTILE":0.85 if i==0 else 0.10},
        ) for i in range(len(items))]
        with patch("nhl_true_blender_engine.engine.finalist_route_evidence",
                   side_effect=receipts), patch(
            "nhl_true_blender_engine.engine._route_vector",
            side_effect=vectors):
            return g16_cross_game_finalists([{"case":i} for i in items],3)

    def test_three_dominating_teammates_do_not_make_three_core_games(self):
        items=[("game-a","a1","LOW_SLOT"),
               ("game-b","b1","HIGH_SLOT"),
               ("game-b","b2","R_CIRCLE"),
               ("game-b","b3","L_POINT")]
        _,report=self.case(items,[])
        first=report["finalists"][0]
        self.assertEqual(first["dominatingDistinctGameIds"],["game-b"])
        self.assertEqual(first["independentOtherGameAlternatives"],1)
        self.assertEqual(first["g16Decision"],"RETAINED")

    def test_different_lane_teammates_reach_g17_unresolved(self):
        items=[("g1","aho","HIGH_SLOT"),("g1","jankowski","LOW_SLOT"),
               ("g2","holmstrom","HIGH_SLOT")]
        _,report=self.case(items,[])
        a,b=report["finalists"][:2]
        self.assertTrue(a["unresolvedG17DifferentLaneFinisherCompetition"])
        self.assertTrue(b["unresolvedG17DifferentLaneFinisherCompetition"])
        self.assertEqual(a["g17SameGameFinisherAlternatives"][0]["playerId"],"jankowski")
        self.assertFalse(a["g17SameGameFinisherAlternatives"][0]["sameLane"])
        self.assertFalse(report["separated"])

    def test_three_different_games_with_one_each_can_be_separated(self):
        items=[("g1","one","HIGH_SLOT"),("g2","two","LOW_SLOT"),
               ("g3","three","L_POINT")]
        _,report=self.case(items,[])
        self.assertEqual(len(report["retainedPlayerIds"]),3)
        self.assertTrue(report["separated"])
        self.assertTrue(all(not x["g17SameGameFinisherAlternatives"]
                            for x in report["finalists"]))


if __name__=="__main__":
    unittest.main()
