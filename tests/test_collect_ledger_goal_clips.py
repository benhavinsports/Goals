import hashlib
import unittest

from nhl_true_blender_engine.player_ledger_clips import annotation
from scripts.collect_ledger_goal_clips import input_fingerprint, review_record


class GoalCaptionReviewQueueTest(unittest.TestCase):
    def setUp(self):
        self.goal = {
            "gameId": "2026020001", "eventId": 15, "shooterId": "10",
            "goalieId": None, "shooterName": "Test Scorer", "date": "2026-10-06",
            "emptyNet": True,
            "clip": "https://nhl.com/video/mtl-wpg-test-6400000000112",
        }

    def test_cache_fingerprint_tracks_goal_identity_and_clip_not_build_timestamp(self):
        ledger = {"skaters": {"10": {"official_goal_events": [{
            "gameId": "2026020001", "eventId": 15, "shooterId": "10",
            "goalieId": None, "clip": self.goal["clip"],
        }]}}}
        first = input_fingerprint(ledger)
        changed_timestamp = {**ledger, "generated_at": "later"}
        self.assertEqual(first, input_fingerprint(changed_timestamp))
        changed_clip = {"skaters": {"10": {"official_goal_events": [{
            "gameId": "2026020001", "eventId": 15, "shooterId": "10",
            "goalieId": None, "clip": self.goal["clip"].replace("0112", "1112"),
        }]}}}
        self.assertNotEqual(first, input_fingerprint(changed_clip))
    def test_empty_net_review_queue_has_only_applicable_shooter_fields(self):
        caption = (self.goal["clip"].replace("https://nhl.com/", "https://www.nhl.com/", 1),
                   "Test Scorer drives down the middle and fires a wrist shot from the high slot into the empty net.")
        row = annotation(self.goal, *caption)
        record = review_record(self.goal, caption, row)
        self.assertIsNone(record)
        row = annotation(self.goal, *caption)
        self.assertNotIn("goalieTarget", row)

    def test_unmatched_caption_is_retained_with_hash_excerpt_and_field_gaps(self):
        caption_text = "Test Scorer scores after a long sequence with a detailed description that does not identify the exact shot type, origin, or scorer role."
        caption = (self.goal["clip"].replace("https://nhl.com/", "https://www.nhl.com/", 1), caption_text)
        record = review_record(self.goal, caption, {})
        self.assertEqual(record["review_status"], "needs_review")
        self.assertEqual(record["reason_code"], "no_unique_supported_field_pattern")
        self.assertEqual(record["missing_fields"], ["finishingAction", "edgeArea", "shooterArchetype"])
        self.assertNotIn("goalieTarget", record["missing_fields"])
        self.assertLessEqual(len(record["review_excerpt"].split()), 20)
        self.assertEqual(record["description_sha256"], hashlib.sha256(caption_text.encode()).hexdigest())

    def test_review_queue_counts_only_missing_values_or_missing_field_receipts(self):
        goal = {**self.goal, "emptyNet": False, "goalieId": "20"}
        current = {
            "finishingAction": "wrist", "ledgerFinishSource": "https://www.nhl.com/video/finish-6400000000112",
            "goalieTarget": "glove_side",
        }
        caption = (goal["clip"].replace("https://nhl.com/", "https://www.nhl.com/", 1),
                   "Test Scorer scores.")
        record = review_record(goal, caption, current)
        self.assertEqual(record["missing_fields"], ["edgeArea", "shooterArchetype", "goalieTarget"])
        self.assertNotIn("finishingAction", record["missing_fields"])
    def test_unavailable_caption_and_missing_clip_are_not_silently_dropped(self):
        unavailable = review_record(self.goal, None, None)
        self.assertEqual(unavailable["reason_code"], "caption_unavailable")
        no_clip = review_record({**self.goal, "clip": None}, None, None)
        self.assertEqual(no_clip["reason_code"], "no_official_goal_clip")


if __name__ == "__main__":
    unittest.main()