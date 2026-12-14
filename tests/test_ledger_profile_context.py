import copy
import unittest

from nhl_true_blender_engine.ledger_profile_context import enrich


class TestProfileContext(unittest.TestCase):
    def setUp(self):
        self.day = "2026-12-12"
        self.time = self.day + "T10:00:00Z"
        self.id = "nhl:player:8470001"
        self.goalie = "nhl:player:8470002"
        self.gid = "2026020123"
        self.source = "https://www.rotowire.com/hockey/nhl-lineups.php"
        edge = "https://api-web.nhle.com/v1/edge/skater-shot-location-detail/8470001/20262027/2"
        self.profile = {"player_id":"8470001", "scouting":{"edge":{"source":edge,"published_at":self.time,
                         "areas":{"high_slot":{"goals":0}}}},
                        "moneypuck":{"player_id":"8470001","situations":{"all":{"ANA":{"goals":0}}}}}
        self.snapshot = {"as_of":self.time,"generated_at":self.time,"official_season_coverage":{"season":"20262027"},
                         "skaters":{"8470001":self.profile},"goalies":{"8470002":{"player_id":8470002}},
                         "source_inventory":{"moneypuck_source":"https://moneypuck.com/data.htm",
                         "moneypuck_observed_at":self.time,"moneypuck_sha256":{"skaters":"a"*64}}}
        self.preview = {"season":"20262027","ledger_as_of":self.time,
                        "cards":{self.id:{"roles":{"skater":{}}},self.goalie:{"roles":{"goalie":{}}}}}
        self.row = {"game_id":self.gid,"team":"ANA","mode":"projected","confirmed":False,"player_id":8470001,
                    "source":self.source,"identity_source":"https://api-web.nhle.com/v1/roster/ANA/current",
                    "published_at":self.time}
        self.run = {"as_of":self.time,"slate":{"date":self.day},"games":[{"game_id":self.gid,"date":self.day,
                    "home_team":"ANA","home_skater_ids":[8470001],"home_goalie":8470002,
                    "home_goalie_status":"EXPECTED","published_at":self.time,"mode":"projected","source":self.source,
                    "start_utc":self.day+"T18:00:00Z"}],"deployments":[dict(self.row,unit="EV:F1")]}

    def compile(self):
        return enrich(self.preview,self.snapshot,self.run,[self.row],"a"*64,"https://github.com/example/archive")

    def test_sources_remain_separate_dated_and_repeatable(self):
        original = copy.deepcopy(self.preview)
        out = self.compile()
        self.assertEqual(self.preview,original)
        self.assertEqual(out,self.compile())
        groups = out["cards"][self.id]["external_context"]
        self.assertEqual(groups["edge_skater"]["receipts"][0]["scope"],"rink_origin_not_goal_mouth")
        self.assertEqual(groups["deployment"]["receipts"][0]["mode"],"projected")
        goalie = out["cards"][self.goalie]["external_context"]["goalie_start"]["receipts"][0]
        self.assertFalse(goalie["value"]["confirmed"])
        self.assertEqual(out["context_coverage"]["moneypuck_skater_players"],1)

    def test_reject_future_unit_wrong_player_source_and_false_confirmation(self):
        self.row["confirmed"] = True
        self.run["deployments"][0]["published_at"] = self.day+"T19:00:00Z"
        self.profile["scouting"]["edge"]["source"] = self.profile["scouting"]["edge"]["source"].replace("8470001","8470009")
        self.profile["moneypuck"]["player_id"] = "8470009"
        groups = self.compile()["cards"][self.id]["external_context"]
        for name in ("lineup","deployment","edge_skater","moneypuck_skater"):
            self.assertEqual(groups[name]["status"],"not_in_source_snapshot")
