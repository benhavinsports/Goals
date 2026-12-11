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

if __name__=="__main__":
    unittest.main()
