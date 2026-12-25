import json
import tempfile
import unittest
from datetime import datetime,timedelta
from pathlib import Path
from nhl_true_blender_engine.player_ledger_snapshot_review import load_live_all,load_live
ROOT=Path(__file__).resolve().parents[1]/"data"
class DatedBatchTest(unittest.TestCase):
    def test_independent_date_publication_and_exact_coverage(self):
        old=ROOT/"ledger-reviewed-live-evidence-2026-12-24.json"
        new=ROOT/"ledger-reviewed-live-evidence-2026-12-25.json"
        check=json.loads(new.read_text())
        stamp=datetime.fromisoformat(check["snapshot_as_of"])
        old_rows=load_live(old,as_of=(stamp-timedelta(seconds=1)).isoformat())
        self.assertEqual(len(old_rows),66)
        self.assertEqual(load_live_all(ROOT,as_of=(stamp-timedelta(seconds=1)).isoformat()),old_rows)
        rows=load_live_all(ROOT,as_of=stamp.isoformat())
        self.assertEqual(len(rows),284)
        self.assertEqual({k:rows[k] for k in old_rows},old_rows)
        self.assertTrue(all(rows[k]["review_published_at"]==stamp.isoformat() for k in set(rows)-set(old_rows)))
    def test_duplicate_goal_between_batches_rejected(self):
        src=ROOT/"ledger-reviewed-live-evidence-2026-12-24.json"
        with tempfile.TemporaryDirectory() as tmp:
            d=Path(tmp)
            for day in ("24","25"):
                (d/f"ledger-reviewed-live-evidence-2026-12-{day}.json").write_bytes(src.read_bytes())
            with self.assertRaises(ValueError):load_live_all(d,as_of="2026-12-26T00:00:00Z")
if __name__=="__main__":unittest.main()
