import unittest
from nhl_true_blender_engine.player_ledger_official import extract, summarize
from nhl_true_blender_engine.player_ledger import build


class OfficialLedgerTest(unittest.TestCase):
    def game(self):
        return {
            "id": 2026020530, "gameDate": "2026-12-13", "gameState": "FINAL",
            "periodDescriptor": {"periodType": "SO"},
            "homeTeam": {"id": 19, "score": 2}, "awayTeam": {"id": 14, "score": 1},
            "rosterSpots": [{"playerId": 8477404, "positionCode": "C",
                             "firstName": {"default": "Jake"}, "lastName": {"default": "Guentzel"}}],
            "plays": [
                {"typeDescKey": "goal", "periodDescriptor": {"periodType": "REG"}, "eventId": 1,
                 "situationCode": "1551", "details": {"scoringPlayerId": 8477404, "goalieInNetId": 8476412,
                                                       "eventOwnerTeamId": 14, "shotType": "tip-in"}},
                {"typeDescKey": "goal", "periodDescriptor": {"periodType": "REG"}, "eventId": 2,
                 "details": {"scoringPlayerId": 3}},
                {"typeDescKey": "goal", "periodDescriptor": {"periodType": "SO"}, "eventId": 3,
                 "details": {"scoringPlayerId": 3}},
            ],
        }

    def test_only_credited_goals_and_no_inferred_net_entry(self):
        rows, _ = extract(self.game(), "2026-12-14T02:00:00Z")
        self.assertEqual([r["eventId"] for r in rows], [1, 2])
        self.assertEqual(rows[0]["officialShotType"], "tip-in")
        self.assertNotIn("goalieTarget", rows[0])
        self.assertNotIn("shooterArchetype", rows[0])
        self.assertTrue(rows[1]["emptyNet"])
        self.assertIsNone(rows[1]["goalieId"])

    def test_failed_nhl_reconciliation_does_not_hide_goal(self):
        payload = self.game()
        payload["homeTeam"]["score"] = 5
        with self.assertRaisesRegex(ValueError, "did not reconcile"):
            extract(payload,"2026-12-14T02:00:00Z")

    def test_both_player_cards_link_to_same_official_receipt(self):
        rows, ids = extract(self.game(),"2026-12-14T02:00:00Z")
        row = {**rows[0], "shooterHandedness": "L"}
        goalie = "8476412"
        ids[goalie] = {"firstName":{"default":"Jordan"},"lastName":{"default":"Binnington"}}
        data = build({}, {}, {}, {}, {"skaters":{"8477404":[row]}, "goalies":{goalie:[row]}, "players":ids})
        self.assertEqual(data["skaters"]["8477404"]["name"], "Jake Guentzel")
        self.assertEqual(data["goalies"][goalie]["official_goal_events"], [row])
        self.assertEqual(summarize([row])["hand_position"], {"L-shot forward": 1})
