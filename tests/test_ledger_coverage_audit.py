import unittest
from nhl_true_blender_engine.ledger_coverage_audit import audit


class CoverageAuditTest(unittest.TestCase):
    def test_shared_events_missing_cards_and_no_sample(self):
        skater, goalie, missing, no_sample = ["nhl:player:" + str(8470000 + i) for i in range(1, 5)]
        ledger = {"as_of": "snapshot", "skaters": {
            "1": {"player_id": "8470001", "active_season_profile": True},
            "3": {"player_id": "8470003", "active_season_profile": True},
            "4": {"player_id": "8470004", "active_season_profile": True},
        }, "goalies": {"2": {"player_id": "8470002", "active_season_profile": True}}}
        cards = {"ledger_as_of": "snapshot", "season": "20262027", "cards": {
            skater: {"name": "Skater", "roles": {"skater": {"event_ids": ["goal"]}}},
            goalie: {"name": "Goalie", "roles": {"goalie": {"event_ids": ["goal"]}}},
            no_sample: {"name": "No Sample", "roles": {"skater": {"event_ids": []}}},
        }, "events": {"goal": {"source_archive_verified": True, "official_source_uri": "https://example.test",
                                "scouting": {"goalieTarget": {"status": "disputed"}}}}}
        report = audit(cards, ledger)
        rows = {row["player_id"]: row for row in report["profiles"]}
        self.assertEqual(report["active_roles"], 4)
        jobs = [job for job in report["event_review_queue"] if job["field"] == "goalieTarget"]
        self.assertEqual(len(jobs), 1)
        self.assertEqual(jobs[0]["state"], "disputed")
        self.assertEqual(len(jobs[0]["affected_roles"]), 2)
        self.assertEqual(rows[missing]["goal_fields"]["goalieTarget"]["sample_status"], "no_card")
        self.assertEqual(rows[no_sample]["goal_fields"]["goalieTarget"]["sample_status"], "no_credited_goal_sample")
        self.assertEqual(rows[skater]["dated_lineup_context"]["lineup"], "not_in_source_snapshot")
        with self.assertRaises(ValueError):
            audit(cards, dict(ledger, as_of="other"))
