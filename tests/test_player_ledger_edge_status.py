import unittest

from nhl_true_blender_engine.player_ledger import edge_recovery_status


class PlayerLedgerEdgeStatusTest(unittest.TestCase):
    def test_available_edge_profile_has_its_official_source(self):
        result = edge_recovery_status(
            "1",
            {"skaters": {"1": {"edge": {"areas": {"high_slot": {"goals": 1}}, "source": "https://api-web.nhle.com/v1/edge/test"}}}},
            {"failed": {}, "no_current_season_tracking": {}},
        )
        self.assertEqual(result["status"], "AVAILABLE")
        self.assertEqual(result["source"], "https://api-web.nhle.com/v1/edge/test")

    def test_official_empty_game_log_is_explicit_no_current_season_tracking(self):
        result = edge_recovery_status(
            "8481743",
            {"skaters": {"8481743": {"edge": {"areas": {}, "source": "https://api-web.nhle.com/v1/edge/8481743"}}}},
            {"failed": {}, "no_current_season_tracking": {"8481743": "https://api-web.nhle.com/v1/player/8481743/game-log/20262027/2"}},
        )
        self.assertEqual(result["status"], "NO_CURRENT_SEASON_TRACKING_DATA")
        self.assertEqual(result["verification_source"], "https://api-web.nhle.com/v1/player/8481743/game-log/20262027/2")

    def test_failed_edge_lookup_stays_visible_and_unverified(self):
        result = edge_recovery_status(
            "8482673",
            {"skaters": {}},
            {"source": "https://api-web.nhle.com/v1/edge/skater-shot-location-detail/{playerId}/20262027/2",
             "failed": {"8482673": "HTTPError: 404"}, "no_current_season_tracking": {}},
        )
        self.assertEqual(result["status"], "UNAVAILABLE_PENDING_VERIFICATION")
        self.assertEqual(result["source"], "https://api-web.nhle.com/v1/edge/skater-shot-location-detail/8482673/20262027/2")
        self.assertIn("404", result["reason"])

    def test_missing_edge_profile_is_not_fabricated_or_marked_zero(self):
        result = edge_recovery_status("9", {"skaters": {}}, {"failed": {}, "no_current_season_tracking": {}})
        self.assertEqual(result, {"status": "NOT_COLLECTED", "source": None, "reason": None})


if __name__ == "__main__":
    unittest.main()
