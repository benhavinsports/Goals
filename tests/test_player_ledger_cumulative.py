"""The current published Ledger is the cumulative foundation of every refresh."""
import unittest
from nhl_true_blender_engine.player_ledger import prior_ledger_inputs, verify_prior_retention

class CumulativeLedgerTest(unittest.TestCase):
    def test_prior_receipts_survive_new_scouting(self):
        event = {"gameId": "2026020001", "eventId": 1, "shooterId": 11, "goalieId": 22}
        current = dict(event, eventId=2)
        prior = {"schema_version": 1, "as_of": "2026-12-16T01:00:00Z",
                 "goalies": {"22": {"player_id": "22", "permanent": {"name": "Goalie"},
                                   "scouting": {"concessions": [event]}}},
                 "skaters": {"11": {"player_id": "11", "permanent": {"name": "Skater"},
                                   "scouting": {"goals": [event], "hands": []},
                                   "joined_goal_events": [event], "official_goal_events": [event]}}}
        permanent, saved = prior_ledger_inputs(prior, {"skaters": {"11": {"goals": [current]}}})
        self.assertEqual(permanent["skaters"]["11"], prior["skaters"]["11"]["permanent"])
        self.assertEqual(saved["skaters"]["11"]["goals"], [event, current])
        self.assertEqual(saved["goalies"]["22"]["concessions"], [event])
        self.assertEqual(verify_prior_retention(prior, prior)["status"], "pass")
        with self.assertRaises(ValueError):
            verify_prior_retention(prior, {"goalies": prior["goalies"], "skaters": {}})
        changed = {"goalies": prior["goalies"], "skaters": {"11": dict(prior["skaters"]["11"], official_goal_events=[])}}
        with self.assertRaises(ValueError):
            verify_prior_retention(prior, changed)
