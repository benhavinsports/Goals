import unittest

from nhl_true_blender_engine.moneypuck_shot_events import (
    SOURCE_TYPE as MONEYPUCK_SOURCE,
    normalize_moneypuck_rows,
)
from nhl_true_blender_engine.shooter_mechanism import (
    SOURCE_TYPE as NHL_SOURCE,
    mechanism_events,
    shooter_mechanism,
)


class MultiSourceMechanismTests(unittest.TestCase):
    def test_moneypuck_rows_are_official_game_joined_and_pregame_only(self):
        url = "https://peter-tanner.com/moneypuck/downloads/shots_2026.zip"
        rows = [{
            "game_id": "2026020001",
            "shooterPlayerId": "8470001",
            "event": "SHOT",
            "shotType": "Wrist",
            "period": "1",
            "time": "120",
            "arenaAdjustedXCord": "80",
            "arenaAdjustedYCord": "5",
            "goalieIdForShot": "8470002",
            "shotID": "mp-shot-1",
        }, {
            "game_id": "2026020002",
            "shooterPlayerId": "8470001",
            "event": "GOAL",
            "shotType": "Snap",
            "period": "2",
            "time": "600",
            "arenaAdjustedXCord": "80",
            "arenaAdjustedYCord": "5",
            "shotID": "mp-future",
        }]
        grouped, coverage = normalize_moneypuck_rows(
            rows,
            game_dates={"2026020001": "2026-11-20", "2026020002": "2026-11-21"},
            target_game_ids={"2026020001", "2026020002"},
            target_player_ids={"8470001"},
            slate_date="2026-11-21",
            source_url=url,
        )
        self.assertEqual(coverage["normalizedEvents"], 1)
        event = grouped["8470001"][0]
        self.assertEqual(event["sourceType"], MONEYPUCK_SOURCE)
        self.assertEqual(event["sourceRecordId"], "mp-shot-1")
        self.assertEqual(event["type"], "shot-on-goal")
        self.assertEqual(event["shotType"], "Wrist")
        self.assertEqual(event["shooterId"], "8470001")

    def test_real_moneypuck_short_game_id_joins_only_verified_nhl_schedule(self):
        # Live provider probe: 2026 MoneyPuck CSV has five-character game_id
        # while NHL official season schedule carries ten-character IDs.
        url = "https://peter-tanner.com/moneypuck/downloads/shots_2026.zip"
        rows = [{
            "game_id": "20156",
            "shooterPlayerId": "8470001",
            "event": "GOAL", "shotType": "Wrist", "period": "1",
            "time": "170", "arenaAdjustedXCord": "80",
            "arenaAdjustedYCord": "5", "shotID": "mp-short-1",
        }, {
            "game_id": "20157", "shooterPlayerId": "8470001",
            "event": "GOAL", "shotType": "Wrist", "period": "1",
            "time": "170", "arenaAdjustedXCord": "80",
            "arenaAdjustedYCord": "5", "shotID": "mp-missing",
        }]
        grouped, coverage = normalize_moneypuck_rows(
            rows, game_dates={"2026020156": "2026-11-12"},
            target_game_ids={"2026020156"},
            target_player_ids={"8470001"}, slate_date="2026-11-23",
            source_url=url)
        self.assertEqual(coverage["normalizedEvents"], 1)
        self.assertEqual(coverage["rejectedRows"]["unknown_game"], 1)
        self.assertEqual(coverage["gameIdResolution"]["short_provider_id_joined"], 1)
        self.assertEqual(grouped["8470001"][0]["gameId"], "2026020156")
        self.assertEqual(grouped["8470001"][0]["providerGameId"], "20156")
        self.assertTrue(grouped["8470001"][0][
            "providerGameIdResolvedOnlyAgainstNhlSchedule"])

    def test_two_provider_goals_do_not_double_count_official_goal(self):
        url = "https://peter-tanner.com/moneypuck/downloads/shots_2026.zip"
        official = "https://api-web.nhle.com/v1/gamecenter/2026020156/play-by-play"
        player = {"id": "8470001", "shotMechanism": {
            "observedAt": "2026-11-23T12:00:00Z", "sourceUrl": official,
            "data": {
                "sourceType": "MULTI_PROVIDER_DATED_SHOT_MECHANISM",
                "playerId": "8470001", "slateDate": "2026-11-23",
                "events": [
                    {"playerId": "8470001", "gameId": "2026020156",
                     "eventId": "55", "type": "goal", "shotType": "Wrist",
                     "scorerPlayerId": "8470001",
                     "sourceType": NHL_SOURCE, "date": "2026-11-12",
                     "sourceUrl": official, "x": 80, "y": 5},
                    {"playerId": "8470001", "gameId": "2026020156",
                     "providerGameId": "20156", "sourceRecordId": "mp-shot-3",
                     "sourceIdentityIsDatasetRecordNotNhlEventId": True,
                     "type": "goal", "shotType": "Wrist",
                     "sourceType": MONEYPUCK_SOURCE, "date": "2026-11-12",
                     "sourceUrl": url, "x": 80, "y": 5},
                ],
            },
        }}
        result = shooter_mechanism(player, {"zone": "LOW_SLOT"}, "2026-11-23")
        self.assertEqual(len(result["ownCreditedShotTypeGoals"]), 1)
        self.assertEqual(len(result["additionalProviderGoalEventObservations"]), 1)
        self.assertTrue(result["MoneyPuckShotActionsCannotDoubleCountOfficialGoals"])
        self.assertTrue(result["supported"])
        self.assertEqual(len(result["ownMechanismEvents"]), 2)

    def test_mechanism_validation_accepts_both_sources_without_conflating_ids(self):
        mp_url = "https://peter-tanner.com/moneypuck/downloads/shots_2026.zip"
        nhl_url = "https://api-web.nhle.com/v1/gamecenter/2026020001/play-by-play"
        rows = [{
            "shooterId": "8470001", "gameId": "2026020001",
            "sourceRecordId": "mp-row-1",
            "sourceIdentityIsDatasetRecordNotNhlEventId": True,
            "sourceType": MONEYPUCK_SOURCE, "date": "2026-11-20",
            "type": "shot-on-goal", "shotType": "Wrist",
            "sourceUrl": mp_url, "x": 80, "y": 5,
        }, {
            "shooterId": "8470001", "gameId": "2026020001",
            "eventId": "45", "date": "2026-11-20",
            "type": "goal", "shotType": "Snap", "sourceUrl": nhl_url,
            "x": 80, "y": 5,
        }]
        result = mechanism_events(rows, "8470001", "2026-11-21")
        self.assertEqual({r["shotType"] for r in result}, {"Wrist", "Snap"})
        self.assertEqual(
            {r["sourceType"] for r in result},
            {MONEYPUCK_SOURCE, NHL_SOURCE},
        )
        self.assertIsNone(next(r for r in result if r["sourceType"] == MONEYPUCK_SOURCE)["eventId"])
        self.assertEqual(next(r for r in result if r["sourceType"] == NHL_SOURCE)["eventId"], "45")

    def test_combined_provider_receipt_reaches_original_g4_evaluator(self):
        url = "https://peter-tanner.com/moneypuck/downloads/shots_2026.zip"
        event = {
            "playerId": "8470001", "gameId": "2026020001",
            "sourceRecordId": "mp-row-1",
            "sourceIdentityIsDatasetRecordNotNhlEventId": True,
            "sourceType": MONEYPUCK_SOURCE, "date": "2026-11-20",
            "type": "shot-on-goal", "shotType": "Wrist",
            "sourceUrl": url, "x": 80, "y": 5,
        }
        from nhl_true_blender_engine.official_defense_coverage import conservative_zone
        zone = conservative_zone(80, 5)
        player = {
            "id": "8470001",
            "shotMechanism": {
                "observedAt": "2026-11-21T12:00:00Z",
                "sourceUrl": url,
                "data": {
                    "sourceType": "MULTI_PROVIDER_DATED_SHOT_MECHANISM",
                    "playerId": "8470001",
                    "slateDate": "2026-11-21",
                    "events": [event],
                },
            },
        }
        result = shooter_mechanism(player, {"zone": zone}, "2026-11-21")
        self.assertFalse(result["supported"])
        self.assertEqual(result["observedShotTypes"], ["Wrist"])
        self.assertEqual(result["ownCreditedShotTypeGoals"], [])
        self.assertEqual(result["ownMechanismEvents"][0]["sourceType"], MONEYPUCK_SOURCE)

    def test_failed_source_does_not_become_gate_elimination(self):
        from pathlib import Path
        source = (Path(__file__).resolve().parents[1] /
                  "nhl_true_blender_engine" / "historical_shots.py").read_text()
        self.assertIn("collect_moneypuck_shot_mechanisms", source)
        self.assertIn("sourceFailureIsNotGateElimination", source)
        self.assertIn("providerEventsRemainSeparatelyIdentified", source)


if __name__ == "__main__":
    unittest.main()
