import unittest

from unrestricted.nhl_edge_goal_zones import parse_goal_zones


class EdgeCreditedGoalZoneTests(unittest.TestCase):
    def test_skater_uses_credited_goals_not_sog(self):
        payload = {
            "data": {
                "player": {"id": 8470001},
                "shotLocationDetails": [
                    {"area": "slot", "goals": 3, "sog": 120},
                    {"area": "leftWing", "goals": 0, "sog": 44},
                ],
            }
        }
        profile = parse_goal_zones(
            payload, "skater", "8470001",
            "https://api-web.nhle.com/v1/edge/skater-shot-location-detail/8470001/now",
            "2026-12-08T10:00:00Z",
        )
        self.assertEqual(profile["total_goals"], 3)
        self.assertEqual(profile["zones"], [
            {"area": "slot", "goals": 3},
            {"area": "leftWing", "goals": 0},
        ])
        self.assertEqual(profile["decision_fields_used"], ["goals"])
        self.assertEqual(profile["attempt_or_save_fields_used"], [])

    def test_goalie_uses_actual_goals_against_not_shots_or_saves(self):
        payload = {
            "data": {
                "player": {"id": 8480001},
                "shotLocationDetails": [
                    {"area": "slot", "goalsAgainst": 4, "shotsAgainst": 99,
                     "saves": 95, "savePctg": 0.96},
                    {"area": "rightWing", "goalsAgainst": 1, "shotsAgainst": 30,
                     "saves": 29, "savePctg": 0.96},
                ],
            }
        }
        profile = parse_goal_zones(
            payload, "goalie", "8480001",
            "https://api-web.nhle.com/v1/edge/goalie-shot-location-detail/8480001/now",
            "2026-12-08T10:00:00Z",
        )
        self.assertEqual(profile["total_goals"], 5)
        self.assertEqual(profile["zones"], [
            {"area": "slot", "goals_against": 4},
            {"area": "rightWing", "goals_against": 1},
        ])
        self.assertEqual(profile["decision_fields_used"], ["goalsAgainst"])
        self.assertEqual(profile["attempt_or_save_fields_used"], [])

    def test_missing_goal_count_is_not_silently_converted_to_zero(self):
        payload = {
            "data": {
                "player": {"id": 8470001},
                "shotLocationDetails": [{"area": "slot", "sog": 20}],
            }
        }
        with self.assertRaises(ValueError):
            parse_goal_zones(payload, "skater", "8470001", "https://example.test", "2026-12-08T10:00:00Z")

    def test_player_identity_mismatch_is_rejected(self):
        payload = {
            "data": {
                "player": {"id": 8470002},
                "shotLocationDetails": [{"area": "slot", "goals": 1}],
            }
        }
        with self.assertRaises(ValueError):
            parse_goal_zones(payload, "skater", "8470001", "https://example.test", "2026-12-08T10:00:00Z")


if __name__ == "__main__":
    unittest.main()
