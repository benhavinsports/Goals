from copy import deepcopy
from hashlib import sha256
import unittest
from unittest.mock import patch

from nhl_true_blender_engine.ledger_identity_evidence import canonical, sha
from nhl_true_blender_engine.ledger_recovery_touch_review import apply


class TouchReviewTest(unittest.TestCase):
    def test_verified_touch_closes_only_the_matching_field_and_retains_claims(self):
        event = "nhl:game:2026020001:event:10"
        state = dict(event_id=event, field="finishingAction", state="disputed")
        other = dict(state, field="goalieTarget")
        clip = "https://www.nhl.com/video/goal"
        recap_uri = "https://www.nhl.com/news/recap"
        claims = {"wrist": [clip], "backhand": [recap_uri]}
        scouting = {
            "conflicts": {event: {"finishingAction": {'"wrist"': ["1"], '"backhand"': ["2"]}}},
            "observations": [
                {"observation_id": i, "claims": {"finishingAction": {"source_uri": u}}}
                for i, u in (("1", clip), ("2", recap_uri))
            ],
        }
        replay = {"season": "20262027", "as_of": "snapshot", "remaining_event_review_queue": [state, other],
                  "scouting_receipts_sha256": sha(scouting), "coverage": {}, "reconciled": [],
                  "profile_recovery_queue": []}
        reference = deepcopy(replay)
        reference["scouting_receipts_sha256"] = "earlier"
        case = {"event_id": event, "official_shot_type": "wrist", "gamecenter_sha256": "archive",
                "clip_url": clip, "expected_claim_sources": claims, "result": {"release": "wrist"}}
        plays = [(event, {}, {"details": {"shotType": "wrist", "highlightClipSharingUrl": clip}},
                  {}, {"evidence_id": "nhl"}, {"raw_payload_sha256": "archive"})]
        with patch("nhl_true_blender_engine.ledger_recovery_touch_review.verified_goal_plays", return_value=plays):
            got = apply(reference, replay, scouting, {}, None, [case])
            self.assertEqual(got["remaining_event_review_queue"], [other])
            self.assertEqual(got["coverage"]["reviewed"], 1)
            self.assertEqual(set(got["reviewed"][0]["original_claims"]), {"wrist", "backhand"})
            with self.assertRaisesRegex(ValueError, "Archived shot or clip"):
                apply(reference, replay, scouting, {}, None, [dict(case, official_shot_type="snap")])
            with self.assertRaisesRegex(ValueError, "Source claims differ"):
                apply(reference, replay, scouting, {}, None, [dict(case, expected_claim_sources={})])
            with self.assertRaisesRegex(ValueError, "Replay differs"):
                apply(dict(reference, remaining_event_review_queue=[state]), replay, scouting, {}, None, [case])
            with self.assertRaisesRegex(ValueError, "Scouting evidence differs"):
                apply(reference, replay, {}, {}, None, [case])

        with patch("nhl_true_blender_engine.ledger_recovery_touch_review.verified_goal_plays",
                   side_effect=lambda *args: [p for p in plays if p[0] in args[-1]]):
            got = apply(reference, replay, scouting, {}, None, [case])
            digest = sha256((canonical(got) + "\n").encode()).hexdigest()
            followed = apply(reference, replay, scouting, {}, None, [],
                             prior_review=[case], prior_report_sha256=digest)
            self.assertEqual(followed["remaining_event_review_queue"], [other])
            self.assertEqual(followed["coverage"]["before"], 1)
            self.assertEqual(followed["coverage"]["reviewed"], 0)
            with self.assertRaisesRegex(ValueError, "unique open finishing disputes"):
                apply(reference, replay, scouting, {}, None, [case],
                      prior_review=[case], prior_report_sha256=digest)
            with self.assertRaisesRegex(ValueError, "did not reproduce"):
                apply(reference, replay, scouting, {}, None, [],
                      prior_review=[case], prior_report_sha256="0"*64)

if __name__ == "__main__":
    unittest.main()
