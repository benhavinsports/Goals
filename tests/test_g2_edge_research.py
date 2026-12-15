import unittest
from unrestricted.g2_edge_research import collect

class G2EdgeResearch(unittest.TestCase):
    def test_uses_slate_season_endpoint_and_own_goals_by_zone(self):
        seen=[]
        def fetch(url):
            seen.append(url)
            return {"data":{"player":{"id": "p1"},"shotLocationDetails":[
                {"area":"High Slot","goals":2,"sog":7},
                {"area":"R Circle","goals":0,"sog":4},
            ]}}
        profiles, receipt=collect([{"player_id":"p1"}],"2026-12-11",
                                  fetch=fetch,observed_at=lambda:"2026-12-11T16:00:00Z")
        self.assertEqual(seen,["https://api-web.nhle.com/v1/edge/skater-shot-location-detail/p1/20262027/2"])
        self.assertEqual(profiles["p1"]["areas"]["high_slot"]["goals"],2)
        self.assertEqual(profiles["p1"]["areas"]["r_circle"]["goals"],0)
        self.assertEqual(receipt["collected"],1)

    def test_rejects_player_identity_mismatch(self):
        profiles, receipt=collect([{"player_id":"p1"}],"2026-12-11",
                                  fetch=lambda url:{"data":{"player":{"id":"wrong"},"shotLocationDetails":[]}})
        self.assertNotIn("p1",profiles)
        self.assertIn("player ID mismatch",receipt["failed"]["p1"])

    def test_edge_404_with_empty_official_game_log_is_explicit_no_tracking_not_zero_goals(self):
        seen=[]
        def fetch(url):
            seen.append(url)
            if "/edge/" in url:
                raise RuntimeError("HTTP 404: not found")
            return {"data":{"gameLog":[]}}
        profiles, receipt=collect([{"player_id":"8481743"}],"2026-12-13",
                                  fetch=fetch,observed_at=lambda:"2026-12-13T16:40:00Z")
        self.assertEqual(profiles["8481743"]["status"],"NO_CURRENT_SEASON_TRACKING_DATA")
        self.assertEqual(profiles["8481743"]["areas"],{})
        self.assertIn("8481743",receipt["no_current_season_tracking"])
        self.assertNotIn("8481743",receipt["failed"])
        self.assertEqual(len(seen),2)

    def test_season_log_404_retries_current_log_before_marking_no_tracking(self):
        seen=[]
        def fetch(url):
            seen.append(url)
            if "/edge/" in url or "/game-log/20262027/2" in url:
                raise RuntimeError("HTTP 404: not found")
            return {"data":{"gameLog":[]}}
        profiles, receipt=collect([{"player_id":"p1"}],"2026-12-11",fetch=fetch)
        self.assertEqual(profiles["p1"]["status"],"NO_CURRENT_SEASON_TRACKING_DATA")
        self.assertEqual(profiles["p1"]["verification_source"],"https://api-web.nhle.com/v1/player/p1/game-log/now")
        self.assertEqual(len(seen),3)

    def test_season_log_404_and_current_log_appearances_remain_unresolved(self):
        seen=[]
        def fetch(url):
            seen.append(url)
            if "/edge/" in url or "/game-log/20262027/2" in url:
                raise RuntimeError("HTTP 404: not found")
            return {"data":{"gameLog":[{"gameId":"2026020500"},{"gameId":"2026020501"}]}}
        profiles, receipt=collect([{"player_id":"p1"}],"2026-12-11",fetch=fetch)
        self.assertNotIn("p1",profiles)
        self.assertIn("2 current-season appearance(s)",receipt["failed"]["p1"])
        self.assertNotIn("p1",receipt["no_current_season_tracking"])
        self.assertEqual(len(seen),3)

    def test_edge_404_with_current_season_games_remains_unresolved_failure(self):
        def fetch(url):
            if "/edge/" in url:
                raise RuntimeError("HTTP 404: not found")
            return {"data":{"gameLog":[{"gameId":"2026020500"}]}}
        profiles, receipt=collect([{"player_id":"p1"}],"2026-12-11",fetch=fetch)
        self.assertNotIn("p1",profiles)
        self.assertIn("p1",receipt["failed"])

if __name__=="__main__":
    unittest.main()
