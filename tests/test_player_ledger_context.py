import unittest

from nhl_true_blender_engine.player_ledger_context import build_context
from nhl_true_blender_engine.player_ledger import build


class PlayerLedgerContextTest(unittest.TestCase):
    def snapshots(self):
        return [
            {
                "artifact_id": 1, "artifact_name": "first.zip", "artifact_created_at": "2026-12-14T01:00:00Z",
                "artifact_digest": "sha256:first", "as_of": "2026-12-14T01:00:00Z", "date": "2026-12-14",
                "roster": [{
                    "game_id": "2026020534", "date": "2026-12-14", "team": "UTA", "player_id": "100",
                    "player": "Test Skater", "mode": "projected", "confirmed": False,
                    "projected_units": ["EV:F3"], "source": "https://www.rotowire.com/hockey/nhl-lineups.php",
                    "published_at": "2026-12-14T01:00:00Z",
                }],
                "deployments": [{
                    "game_id": "2026020534", "date": "2026-12-14", "team": "UTA", "player_id": "100",
                    "unit": "EV:F3", "role": "finisher", "mode": "projected", "confirmed": False,
                    "source": "https://www.rotowire.com/daily/nhl/nhl_adv_lineups.php",
                    "role_evidence_source": "https://www.nhl.com/news/example-recap",
                    "role_evidence_goal": {"gameId": "2026020495", "eventId": "931"},
                    "not_current_role_confirmation": True, "published_at": "2026-12-14T01:00:00Z",
                }],
                "games": [{
                    "game_id": "2026020534", "date": "2026-12-14", "away_team": "UTA", "home_team": "COL",
                    "away_goalie": "200", "home_goalie": "201", "away_goalie_status": "EXPECTED",
                    "home_goalie_status": "CONFIRMED", "mode": "projected", "confirmed": False,
                    "source": "https://www.rotowire.com/hockey/nhl-lineups.php",
                    "lineup_source": "https://www.rotowire.com/hockey/nhl-lineups.php",
                    "published_at": "2026-12-14T01:00:00Z", "start_utc": "2026-12-15T02:00:00Z",
                }],
            },
            {
                "artifact_id": 2, "artifact_name": "second.zip", "artifact_created_at": "2026-12-14T02:00:00Z",
                "artifact_digest": "sha256:second", "as_of": "2026-12-14T02:00:00Z", "date": "2026-12-14",
                "roster": [
                    {
                        "game_id": "2026020534", "date": "2026-12-14", "team": "UTA", "player_id": "100",
                        "player": "Test Skater", "mode": "projected", "confirmed": False,
                        "projected_units": ["EV:F2"], "source": "https://www.rotowire.com/hockey/nhl-lineups.php",
                        "published_at": "2026-12-14T02:00:00Z",
                    },
                    {
                        "game_id": "2026020534", "date": "2026-12-14", "team": "UTA", "player_id": "100",
                        "player": "Test Skater", "mode": "projected", "confirmed": False,
                        "projected_units": ["EV:F2"], "source": "https://www.rotowire.com/hockey/nhl-lineups.php",
                        "published_at": "2026-12-14T01:30:00Z",
                    },
                ],
                "deployments": [], "games": [],
            },
        ]

    def test_preserves_distinct_line_snapshots_and_keeps_latest_duplicate(self):
        result = build_context(self.snapshots())
        rows = result["skaters"]["100"]["lineup_observations"]
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["projected_units"], ["EV:F2"])
        self.assertEqual(rows[0]["published_at"], "2026-12-14T02:00:00Z")
        self.assertEqual(rows[1]["projected_units"], ["EV:F3"])
        self.assertEqual(result["source_artifact_count"], 2)

    def test_deployment_is_explicitly_not_current_role_confirmation(self):
        result = build_context(self.snapshots())
        row = result["skaters"]["100"]["deployment_observations"][0]
        self.assertEqual(row["role"], "finisher")
        self.assertTrue(row["not_current_role_confirmation"])
        self.assertEqual(row["role_evidence_goal"], {"gameId": "2026020495", "eventId": "931"})

    def test_goalie_start_statuses_are_separate_per_game_side(self):
        result = build_context(self.snapshots())
        away = result["goalies"]["200"]["goalie_start_observations"][0]
        home = result["goalies"]["201"]["goalie_start_observations"][0]
        self.assertEqual((away["home_away"], away["goalie_status"]), ("away", "EXPECTED"))
        self.assertEqual((home["home_away"], home["goalie_status"]), ("home", "CONFIRMED"))
        self.assertTrue(home["confirmed"])
        self.assertEqual(home["mode"], "confirmed")
        self.assertFalse(home["game_confirmed"])

    def test_expected_goalie_does_not_inherit_confirmed_game_mode(self):
        snapshots = self.snapshots()
        snapshots[0]["games"][0].update(mode="confirmed", confirmed=True)
        row = build_context(snapshots)["goalies"]["200"]["goalie_start_observations"][0]
        self.assertEqual(row["mode"], "projected")
        self.assertFalse(row["confirmed"])
        self.assertEqual(row["game_mode"], "confirmed")
        self.assertTrue(row["game_confirmed"])

    def test_previous_context_is_preserved_when_old_input_artifacts_expire(self):
        previous = build_context(self.snapshots()[:1])
        cached = build_context(self.snapshots()[1:])
        newest = {
            "artifact_id": 3, "artifact_name": "third.zip", "artifact_created_at": "2026-12-15T01:00:00Z",
            "artifact_digest": "sha256:third", "as_of": "2026-12-15T01:00:00Z", "date": "2026-12-15",
            "roster": [{
                "game_id": "2026020540", "date": "2026-12-15", "team": "UTA", "player_id": "101",
                "player": "New Test Skater", "mode": "projected", "confirmed": False,
                "projected_units": ["EV:F1"], "source": "https://www.rotowire.com/hockey/nhl-lineups.php",
                "published_at": "2026-12-15T01:00:00Z",
            }],
            "deployments": [],
            "games": [{
                "game_id": "2026020540", "date": "2026-12-15", "away_team": "UTA", "home_team": "COL",
                "away_goalie": "202", "home_goalie": "203", "away_goalie_status": "EXPECTED",
                "home_goalie_status": "CONFIRMED", "mode": "projected", "confirmed": False,
                "source": "https://www.rotowire.com/hockey/nhl-lineups.php",
                "lineup_source": "https://www.rotowire.com/hockey/nhl-lineups.php",
                "published_at": "2026-12-15T01:00:00Z", "start_utc": "2026-12-16T02:00:00Z",
            }],
        }
        merged = build_context([newest], previous=[previous, cached])
        self.assertEqual(merged["source_artifact_count"], 3)
        self.assertEqual(merged["source_snapshot_count"], 3)
        self.assertIn("100", merged["skaters"])
        self.assertIn("101", merged["skaters"])
        self.assertEqual(len(merged["skaters"]["100"]["lineup_observations"]), 2)
        self.assertEqual(merged["skaters"]["101"]["lineup_observations"][0]["game_id"], "2026020540")
        self.assertIn("200", merged["goalies"])
        self.assertIn("201", merged["goalies"])
        self.assertIn("202", merged["goalies"])
        self.assertIn("203", merged["goalies"])
        self.assertEqual(merged["as_of"], "2026-12-15T01:00:00Z")

    def test_player_card_builder_attaches_dated_context_without_changing_selection(self):
        context = build_context(self.snapshots())
        permanent = {"skaters": {"100": {"name": "Test Skater", "position": "C"}}, "goalies": {}}
        master = {"skaters": {"players": {}}, "goalies": {"players": {}}}
        scouting = {"skaters": {}, "goalies": {}}
        official = {"players": {}, "hands": {}, "skaters": {}, "goalies": {}}
        result = build(permanent, master, scouting, {}, official, context)
        card = result["skaters"]["100"]
        self.assertEqual(len(card["lineup_observations"]), 2)
        self.assertEqual(len(card["deployment_observations"]), 1)
        self.assertEqual(card["field_coverage"]["lineup_observations"], 2)
        self.assertEqual(result["counts"]["skaters_with_dated_lineup"], 1)
        self.assertEqual(result["counts"]["skaters_with_dated_deployment"], 1)


if __name__ == "__main__":
    unittest.main()
