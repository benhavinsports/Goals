import unittest

from nhl_true_blender_engine.ledger_recovery_batch import disposition


class RecoveryBatchTest(unittest.TestCase):
    def test_requires_goalie_and_does_not_infer_finishing_route(self):
        p = {"details": {"shotType": "tip-in", "goalieInNetId": 27}}
        self.assertEqual(disposition("finishingAction", {}, p, {}), ("source_backed", "deflection"))
        self.assertIsNone(disposition("shooterArchetype", {}, p, {}))
        p["details"]["shotType"] = "slap"
        self.assertIsNone(disposition("finishingAction", {}, p, {}))
        p["details"] = {"shotType": "deflected"}
        self.assertIsNone(disposition("finishingAction", {}, p, {}))

    def test_checks_correct_side_for_empty_net(self):
        game = {"awayTeam": {"id": 1}, "homeTeam": {"id": 2}}
        p = {"situationCode": "1560", "details": {"eventOwnerTeamId": 1}}
        expected = ("not_applicable_empty_net", None)
        self.assertEqual(disposition("goalieTarget", {"empty_net": True}, p, game), expected)
        p["details"]["eventOwnerTeamId"] = 2
        self.assertIsNone(disposition("goalieTarget", {"empty_net": True}, p, game))
        p["situationCode"] = "0651"
        self.assertEqual(disposition("goalieTarget", {"empty_net": True}, p, game), expected)
        self.assertIsNone(disposition("goalieTarget", {"empty_net": False}, p, game))
