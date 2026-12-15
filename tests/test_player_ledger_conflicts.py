import unittest
import json
from pathlib import Path

from nhl_true_blender_engine.player_ledger_conflicts import attach, index
from nhl_true_blender_engine.player_ledger import build


class PlayerLedgerConflictReviewTests(unittest.TestCase):
    def record(self, status="source_conflict", field="goalieTarget", game="2026020001", event="15", scorer="10", goalie="20"):
        return {
            "event_id": f"nhl:game:{game}:event:{event}",
            "scorer": f"nhl:player:{scorer}",
            "goalie": f"nhl:player:{goalie}",
            "field": field,
            "status": status,
            "source_variants": {
                "five_hole": ["https://www.nhl.com/video/example-6400000000001"],
                "glove_side": ["https://www.nhl.com/news/example-recap"],
            },
            "note": "The replay and recap disagree; the puck is obscured at the line.",
            "review": {"finding": "not independently adjudicated"},
        }

    def payload(self, records=None):
        rows = records if records is not None else [self.record()]
        open_count = sum(x["status"] not in {"source_backed", "compatible_claims"} for x in rows)
        return {
            "schema_version": 1,
            "coverage": {
                "snapshot_as_of": "2026-12-14T14:34:09Z",
                "disputes_reviewed": len(rows),
                "disputes_remaining": open_count,
            },
            "additional_validation": {
                "archive_exact_event_receipts_checked": len(rows),
                "broadcast_caption_rechecks": 1,
            },
            "results": rows,
        }

    def event(self):
        return {
            "gameId": "2026020001", "eventId": 15, "shooterId": "10", "goalieId": "20",
            "date": "2026-12-01", "period": 2, "timeInPeriod": "05:11",
            "officialShotType": "wrist", "emptyNet": False,
            "source": "https://api-web.nhle.com/v1/gamecenter/2026020001/play-by-play",
            "official_source": "https://api-web.nhle.com/v1/gamecenter/2026020001/play-by-play",
            "goalieTarget": "glove_side",
            "ledgerTargetSource": "https://www.nhl.com/video/example-6400000000002",
        }

    def test_frozen_and_live_registers_merge_without_losing_scope_or_source_hashes(self):
        root = Path(__file__).resolve().parents[1]
        frozen = json.loads((root / "data/ledger-dec14-conflict-register.json").read_text())
        live = json.loads((root / "data/ledger-live-conflict-register-2026-12-15.json").read_text())
        by_event, summary = index({"registers": [frozen, live]})
        self.assertEqual(summary["total"], sum(x["total"] for x in summary["registers"]))
        self.assertEqual(summary["open"], sum(x["open"] for x in summary["registers"]))
        self.assertEqual(summary["resolved"], sum(x["resolved"] for x in summary["registers"]))
        self.assertEqual(summary["by_scope"]["frozen"]["total"], len(frozen["results"]))
        self.assertEqual(summary["by_scope"]["live"]["total"], len(live["results"]))
        self.assertEqual(summary["by_scope"]["frozen"]["open"], frozen["coverage"]["disputes_remaining"])
        self.assertEqual(summary["by_scope"]["live"]["open"], live["coverage"]["disputes_remaining"])
        self.assertEqual(summary["by_scope"]["frozen"]["resolved"], len(frozen["results"]) - frozen["coverage"]["disputes_remaining"])
        self.assertEqual(summary["by_scope"]["live"]["resolved"], len(live["results"]) - live["coverage"]["disputes_remaining"])
        self.assertEqual(summary["as_of"], "2026-12-15T09:38:00Z")
        self.assertIn(("2026020213", "747", "8483499", "8482137"), by_event)
        self.assertIn(("2026020299", "562", "8481540", "8480280"), by_event)
        self.assertIn("live-2026-12-15", [row["register_id"] for row in by_event[("2026020213", "747", "8483499", "8482137")]])
        self.assertEqual(summary["archive_exact_event_receipts_checked"], 26)
        self.assertEqual(summary["broadcast_caption_rechecks"], 23)

    def test_register_summary_preserves_open_and_resolved_statuses(self):
        rows = [
            self.record("source_conflict"),
            self.record("partially_resolved", "finishingAction"),
            self.record("zone_boundary_unresolved", "edgeArea"),
            self.record("source_backed", "shooterArchetype"),
            self.record("compatible_claims", "finishingAction", "2026020002", "16"),
        ]
        by_event, summary = index(self.payload(rows))
        self.assertEqual(summary["total"], 5)
        self.assertEqual(summary["open"], 3)
        self.assertEqual(summary["resolved"], 2)
        self.assertEqual(summary["by_status"]["source_conflict"], 1)
        self.assertEqual(summary["archive_exact_event_receipts_checked"], 5)
        self.assertEqual(len(by_event[("2026020001", "15", "10", "20")]), 4)
        self.assertEqual(len(by_event[("2026020002", "16", "10", "20")]), 1)

    def test_register_timestamp_uses_top_level_snapshot_as_of(self):
        payload = self.payload()
        payload["snapshot_as_of"] = "2026-12-14T14:34:09.346360+00:00"
        by_event, summary = index(payload)
        self.assertEqual(summary["as_of"], payload["snapshot_as_of"])

    def test_attachment_requires_game_event_scorer_and_goalie_identity(self):
        by_event, _ = index(self.payload())
        row = self.event()
        attach(row, by_event)
        self.assertEqual(len(row["field_reviews"]), 1)
        self.assertEqual(row["field_review_status"], "open_conflict")
        self.assertEqual(row["field_conflicts"][0]["status"], "source_conflict")
        for override in (
            {"gameId": "2026020002"}, {"eventId": 16}, {"shooterId": "11"}, {"goalieId": "21"},
        ):
            other = {**self.event(), **override}
            attach(other, by_event)
            self.assertNotIn("field_reviews", other)

    def test_attachment_never_overwrites_the_existing_event_field(self):
        by_event, _ = index(self.payload())
        row = self.event()
        original = (row["goalieTarget"], row["ledgerTargetSource"])
        attach(row, by_event)
        self.assertEqual((row["goalieTarget"], row["ledgerTargetSource"]), original)
        self.assertEqual(set(row["field_conflicts"][0]["source_variants"]), {"five_hole", "glove_side"})

    def test_invalid_source_and_duplicate_review_are_rejected(self):
        bad = self.record()
        bad["source_variants"]["glove_side"] = ["https://example.com/not-official"]
        with self.assertRaisesRegex(ValueError, "Untrusted source"):
            index(self.payload([bad]))
        duplicate = self.record()
        with self.assertRaisesRegex(ValueError, "Duplicate field review"):
            index(self.payload([self.record(), duplicate]))

    def test_player_cards_receive_identical_conflict_records_without_selection_changes(self):
        event = self.event()
        official = {
            "players": {
                "10": {"firstName": {"default": "Test"}, "lastName": {"default": "Scorer"}, "positionCode": "C"},
                "20": {"firstName": {"default": "Test"}, "lastName": {"default": "Goalie"}, "positionCode": "G"},
            },
            "hands": {},
            "skaters": {"10": [event]},
            "goalies": {"20": [event]},
        }
        cards = build({}, {}, {}, {}, official, {}, self.payload())
        self.assertEqual(cards["counts"]["field_reviews"], 1)
        self.assertEqual(cards["counts"]["open_field_conflicts"], 1)
        self.assertEqual(cards["field_review_summary"]["open"], 1)
        for role, pid in (("skaters", "10"), ("goalies", "20")):
            card = cards[role][pid]
            self.assertEqual(card["field_coverage"]["open_field_conflicts"], 1)
            for view in ("official_goal_events", "joined_goal_events"):
                saved = card[view][0]
                self.assertEqual(saved["goalieTarget"], "glove_side")
                self.assertEqual(saved["ledgerTargetSource"], event["ledgerTargetSource"])
                self.assertEqual(saved["field_reviews"][0]["status"], "source_conflict")
                self.assertEqual(saved["field_conflicts"][0]["field"], "goalieTarget")


if __name__ == "__main__":
    unittest.main()
