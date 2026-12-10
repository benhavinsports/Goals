import unittest

from test_unrestricted_g0_g6_review import DAY, inputs
from unrestricted.run_g0_g10 import run


class CanonicalG4(unittest.TestCase):
    def execute_with_shooter_target(self, target):
        ledger, roster = inputs()
        ledger["stop_after_g6"] = False
        ledger["historicalOfficialPbpEvents"][0].update(goalieTarget=target, delivery="set_pass")
        ledger["opportunities"][0].update(goalie_target=target, creation="set_pass")
        return run(ledger, roster, DAY)["gate_trace"]

    def test_same_action_and_lane_with_unknown_net_entry_enter_g7(self):
        trace = self.execute_with_shooter_target(None)
        got = next(r for r in trace["G4"]["records"] if r["player_id"] == "1")
        self.assertEqual(got["decision"], "CARRY_FLAGGED")
        self.assertFalse(got["aligned_mechanisms"][0]["scorer_net_entry_verified"])
        deploy = next(r for r in trace["G5"]["records"] if r["player_id"] == "1")
        self.assertIsNone(deploy["current_access"][0]["historical_net_entry_target"])
        self.assertIn("1", [r["player_id"] for r in trace["G7"]["records"]])
        self.assertIn("1", [r["player_id"] for r in trace["G8"]["records"] if r["advanced"]])

    def test_known_different_target_is_not_an_unknown(self):
        trace = self.execute_with_shooter_target("blocker_side")
        got = next(r for r in trace["G4"]["records"] if r["player_id"] == "1")
        self.assertEqual(got["aligned_mechanisms"], [])
        self.assertNotIn("1", [r["player_id"] for r in trace["G7"]["records"]])
