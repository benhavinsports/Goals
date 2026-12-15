import unittest

from nhl_true_blender_engine.ledger_recovery_reconciliation import split_finish


class FinishReconciliationTest(unittest.TestCase):
    def test_distinct_dimensions_require_official_release(self):
        self.assertEqual(split_finish({"one_timer", "slap"}, "slap"),
                         {"release": "slap", "timing": "one_timer"})
        self.assertEqual(split_finish({"put_back", "backhand"}, "backhand"),
                         {"release": "backhand", "rebound_finish": "put_back"})
        self.assertIsNone(split_finish({"one_timer", "slap"}, "snap"))
        self.assertIsNone(split_finish({"snap", "wrist"}, "snap"))
        self.assertIsNone(split_finish({"backhand", "snap", "put_back"}, "backhand"))
        self.assertIsNone(split_finish({"deflection", "slap"}, "slap"))
