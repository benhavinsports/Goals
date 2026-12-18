import copy
import unittest
from test_ledger_identity_evidence import fixture
from nhl_true_blender_engine.ledger_identity_evidence import build, canonical
from nhl_true_blender_engine.ledger_scouting_receipts import join


class TestScoutingReceipts(unittest.TestCase):
    def setUp(self):
        self.snapshot = fixture()
        self.event = self.snapshot["skaters"]["8470001"]["official_goal_events"][0]
        eid = build(self.snapshot)["receipts"][0]["evidence_id"]
        self.manifest = {
            "season": "20262027",
            "games": {"2026020001": {"capture_id": "capture-a"}},
            "ledger_receipt_links": {eid: {"capture_id": "capture-a", "status": "matches",
                                            "source_record_id": "2026020001/10"}},
        }
        first = dict(self.event, goalieTarget="glove", annotation_source="https://www.nhl.com/video/example")
        self.first = {"clip": {"annotations": [first, dict(first)]}}

    def test_deduplicates_and_does_not_mutate_sources(self):
        saved = copy.deepcopy((self.snapshot, self.manifest, self.first))
        once = join(self.snapshot, self.manifest, self.first)
        self.assertEqual(saved, (self.snapshot, self.manifest, self.first))
        self.assertEqual(once["coverage"], {"linked": 1, "sourced_goals": 1, "conflicting_goals": 0})
        self.assertEqual(canonical(once), canonical(join(self.snapshot, self.manifest, self.first, once)))

    def test_carries_forward_and_preserves_conflicting_source_claim(self):
        prior = join(self.snapshot, self.manifest, self.first)
        later = copy.deepcopy(self.first)
        later["clip"]["annotations"] = [dict(later["clip"]["annotations"][0], goalieTarget="blocker")]
        out = join(self.snapshot, self.manifest, later, prior)
        self.assertEqual(out["coverage"]["conflicting_goals"], 1)
        self.assertEqual({item["present_in_input"] for item in out["observations"]}, {True, False})
        self.assertEqual(len(out["observations"]), 2)

    def test_rejects_wrong_player_and_unverified_archive(self):
        incorrect = copy.deepcopy(self.first)
        incorrect["clip"]["annotations"][0]["goalieId"] = "8470003"
        self.assertEqual(join(self.snapshot, self.manifest, incorrect)["coverage"]["identity_or_date_mismatch"], 1)
        manifest = copy.deepcopy(self.manifest)
        manifest["games"]["2026020001"]["capture_id"] = "other"
        self.assertEqual(join(self.snapshot, manifest, self.first)["coverage"]["upstream_not_verified"], 1)

    def test_tampered_history_fails(self):
        old = join(self.snapshot, self.manifest, self.first)
        old["observations"][0]["raw_value"]["goalieTarget"] = "blocker"
        with self.assertRaisesRegex(ValueError, "altered"):
            join(self.snapshot, self.manifest, {}, old)
