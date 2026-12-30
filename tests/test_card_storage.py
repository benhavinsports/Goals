import gzip
import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from unrestricted import card_storage


class CardStorageTests(unittest.TestCase):
    def test_large_card_and_revision_are_lossless(self):
        with tempfile.TemporaryDirectory() as root, patch.object(card_storage, "LIMIT", 4096):
            path = Path(root) / "2026-12-22.json"
            result = dict(core=["a", "b", "c"], gate_trace={"G7": {}, "G10": {}},
                          evaluated=["x" * 10000])
            card_storage.save_card(path, result, exclusive=True)
            first = json.loads(path.read_text())
            self.assertEqual(first["core"], result["core"])
            with self.assertRaises(FileExistsError):
                card_storage.save_card(path, result, exclusive=True)
            result2 = dict(result, evaluated=["y" * 12000])
            card_storage.save_card(path, result2)
            for card, expected in [(first, result), (json.loads(path.read_text()), result2)]:
                info = card["full_result"]
                raw = gzip.decompress(Path(info["path"]).read_bytes())
                self.assertEqual(hashlib.sha256(raw).hexdigest(), info["sha256_uncompressed"])
                self.assertEqual(json.loads(raw), expected)
            card_storage.save_card(path, {"core": ["a"]})
            self.assertEqual(json.loads(path.read_text()), {"core": ["a"]})

class ReviewedG0RevisionTests(unittest.TestCase):
    def test_only_full_pregame_g0_restoration_with_exact_new_review_receipt(self):
        from datetime import datetime, timezone
        from copy import deepcopy
        times=[{"game_id":"a","start_utc":"2026-12-30T21:00:00Z"},
               {"game_id":"b","start_utc":"2026-12-30T22:00:00Z"}]
        def g(id, resolved):
            return {"game_id":id,"attacking_side":"home" if resolved else None,
                    "target_goalie":"q" if resolved else None,"target_shot_origin_zone":"r_circle" if resolved else None,
                    "selected_edge_evidence":{"ledger_dna_concessions":[{"event":["p","1","s","q"],"action":"wrist","target":"blocker_side"}]} if resolved else None}
        prior=dict(date="2026-12-30",as_of="2026-12-30T13:00:00Z",games=times,gate_trace={"G0":{"records":[g("a",True),g("b",False)]}},goal_scorer_dna_receipt={"master_ledger_sha256":"a"})
        result=dict(date="2026-12-30",as_of="2026-12-30T14:00:00Z",pregame=True,certified=True,games=times,
                    gate_trace={"G0":{"records":[g("a",True),g("b",True)]},"G1":{"records":[{"game_id":"a","complete":True},{"game_id":"b","complete":True}]}},goal_scorer_dna_receipt={"master_ledger_sha256":"b"})
        receipt={("p","1","s","q"):{"review_published_at":"2026-12-30T13:30:00Z","fields":{"goalieTarget":{"value":"blocker_side","source":"https://example.org","source_sha256":"c"*64}}}}
        issued=datetime(2026,12,30,15,tzinfo=timezone.utc)
        got=card_storage.reviewed_g0_coverage_revision(prior,result,issued=issued,review_index=receipt)
        self.assertEqual(got["gate_changing_evidence"][0]["game_id"],"b")
        for altered in [dict(result,certified=False),dict(result,pregame=False),dict(result,goal_scorer_dna_receipt={"master_ledger_sha256":"a"}),dict(result,official_input_capture={"frozen_game_ids":["a"]})]:
            self.assertIsNone(card_storage.reviewed_g0_coverage_revision(prior,altered,issued=issued,review_index=receipt))
        self.assertIsNone(card_storage.reviewed_g0_coverage_revision(prior,result,issued=issued,review_index={}))
        self.assertIsNone(card_storage.reviewed_g0_coverage_revision(prior,result,issued=datetime(2026,12,30,21,tzinfo=timezone.utc),review_index=receipt))
        changed=deepcopy(result);changed["gate_trace"]["G0"]["records"][0]["target_shot_origin_zone"]="l_circle"
        self.assertIsNone(card_storage.reviewed_g0_coverage_revision(prior,changed,issued=issued,review_index=receipt))
