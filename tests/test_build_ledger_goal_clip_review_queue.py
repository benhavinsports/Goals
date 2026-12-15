import unittest

from scripts.build_ledger_goal_clip_review_queue import build


class FinalAuditReviewQueueTest(unittest.TestCase):
    def test_queue_is_derived_from_final_audit_and_keeps_conflicts_separate(self):
        key = {"gameId": "2026020001", "eventId": "15", "shooterId": "10", "goalieId": "20"}
        snapshot = {"skaters": {"10": {"name": "Test Scorer", "joined_goal_events": [{
            **key, "date": "2026-10-06", "emptyNet": False,
            "clip": "https://www.nhl.com/video/test-6400000000112",
        }]}}}
        states = {
            "finishingAction": {"state": "unverified", "value": None, "source": None},
            "goalieTarget": {"state": "source_backed", "value": "glove_side", "source": "https://www.nhl.com/video/test-6400000000112"},
            "edgeArea": {"state": "conflicting", "value": "high_slot", "source": "https://www.nhl.com/video/test-6400000000112"},
            "shooterArchetype": {"state": "not_applicable", "value": None, "source": None},
        }
        audit = {
            "season": "20262027", "generated_at": "2026-12-15T13:00:00Z",
            "event_rows": [{
                "game_id": "2026020001", "event_id": "15", "shooter": "10", "goalie": "20",
                "date": "2026-10-06", "empty_net": False,
                "official_record": "https://api-web.nhle.com/v1/gamecenter/2026020001/play-by-play",
                "fields": states,
            }],
            "event_field_states": {
                "finishingAction": {"unverified": 1},
                "goalieTarget": {"source_backed": 1},
                "edgeArea": {"conflicting": 1},
                "shooterArchetype": {"not_applicable": 1},
            },
        }
        collected = {
            "input_goal_clip_sha256": "a" * 64,
            "coverage": {"descriptions_reviewed": 1},
            "review_queue": [{
                **key, "review_status": "needs_review", "reason_code": "caption_supports_only_subset_of_fields",
                "review_excerpt": "Test Scorer scores.", "description_sha256": "b" * 64,
                "missing_fields": ["finishingAction", "goalieTarget"],
            }],
        }
        result = build(snapshot, audit, collected)
        self.assertEqual(len(result["review_queue"]), 1)
        row = result["review_queue"][0]
        self.assertEqual(row["missing_fields"], ["finishingAction"])
        self.assertEqual(row["annotation_fields"], ["goalieTarget"])
        self.assertEqual(row["conflicting_fields"], ["edgeArea"])
        self.assertEqual(row["not_applicable_fields"], ["shooterArchetype"])
        self.assertEqual(result["coverage"]["caption_review_queue_field_gaps"], 1)
        self.assertTrue(result["coverage"]["review_queue_matches_final_audit"])

    def test_empty_net_goalie_target_is_not_counted_as_missing(self):
        snapshot = {"skaters": {"10": {"name": "Test Scorer", "joined_goal_events": [{
            "gameId": "2026020001", "eventId": "16", "shooterId": "10", "goalieId": None,
            "date": "2026-10-06", "emptyNet": True,
            "clip": "https://www.nhl.com/video/test-6400000000112",
        }]}}}
        states = {
            "finishingAction": {"state": "unverified"},
            "goalieTarget": {"state": "not_applicable"},
            "edgeArea": {"state": "unverified"},
            "shooterArchetype": {"state": "source_backed"},
        }
        audit = {
            "season": "20262027", "generated_at": "2026-12-15T13:00:00Z",
            "event_rows": [{"game_id": "2026020001", "event_id": "16", "shooter": "10",
                            "goalie": None, "date": "2026-10-06", "empty_net": True, "fields": states}],
            "event_field_states": {
                "finishingAction": {"unverified": 1}, "goalieTarget": {"not_applicable": 1},
                "edgeArea": {"unverified": 1}, "shooterArchetype": {"source_backed": 1},
            },
        }
        result = build(snapshot, audit, {"coverage": {}, "review_queue": []})
        self.assertEqual(result["coverage"]["caption_review_queue_field_gaps"], 2)
        self.assertEqual(result["review_queue"][0]["missing_fields"], ["finishingAction", "edgeArea"])
        self.assertEqual(result["review_queue"][0]["not_applicable_fields"], ["goalieTarget"])


if __name__ == "__main__":
    unittest.main()