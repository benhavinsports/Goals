"""Confirm replay inputs and official grades cannot be mislabeled as performance."""
import hashlib
import json
import sqlite3
import tempfile
import unittest
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

from scripts.freeze_pregame_replay_inputs import freeze_pregame_inputs
from scripts.compare_frozen_core_replays import compare


class FrozenSourceTests(unittest.TestCase):
    def test_archive_created_before_any_selection(self):
        with tempfile.TemporaryDirectory() as root:
            con = sqlite3.connect(":memory:")
            con.row_factory = sqlite3.Row
            con.execute("CREATE TABLE evidence(slate_date TEXT,source_url TEXT,"
                        "observed_at TEXT,evidence_id TEXT)")
            now = datetime.now(timezone.utc)
            source = (now - timedelta(minutes=3)).isoformat()
            con.execute("INSERT INTO evidence VALUES(?,?,?,?)",
                        ("2026-11-23", "https://api-web.nhle.com/v1/score/2026-11-23",
                         source, "pregame-source-1"))
            con.commit()  # SQLite backup requires a committed source snapshot.
            snapshot = {"games": [{"id": "2026020456", "gameState": "PRE",
                                    "startUTC": (now+timedelta(hours=3)).isoformat()}]}
            result = freeze_pregame_inputs(
                con, snapshot, "2026-11-23", "PROJECTED", now, root)
            self.assertEqual(result["status"], "FROZEN_FULL_SLATE_PREPUCK")
            path = Path(result["relativeArchivePath"])
            self.assertTrue(path.exists())
            with zipfile.ZipFile(path) as z:
                manifest = json.loads(z.read("manifest.json"))
                inputs = manifest["slates"]["2026-11-23"]
                self.assertEqual(hashlib.sha256(
                    z.read(inputs["snapshot"])).hexdigest(), inputs["snapshotSha256"])
                self.assertEqual(hashlib.sha256(
                    z.read(inputs["evidenceDb"])).hexdigest(), inputs["evidenceDbSha256"])
            con.close()

    def test_postpuck_snapshot_is_not_called_pregame(self):
        with tempfile.TemporaryDirectory() as root:
            con = sqlite3.connect(":memory:")
            now = datetime.now(timezone.utc)
            snapshot = {"games": [{"id": "game1", "gameState": "LIVE",
                                    "startUTC": (now-timedelta(minutes=1)).isoformat()}]}
            result = freeze_pregame_inputs(
                con, snapshot, "2026-11-23", "PROJECTED", now, root)
            self.assertEqual(result["status"], "NOT_FULL_SLATE_PREPUCK")
            self.assertFalse(list(Path(root).rglob("*.zip")))
            con.close()


class PairedGradeTests(unittest.TestCase):
    def fixture(self, goals):
        legs = [{"gameId": str(i), "playerId": str(100+i)}
                for i in range(3)]
        selection = {"status": "REPLAYED", "cutoff": "2026-11-23T17:00:00+00:00",
                     "stage": "PROJECTED", "snapshotSha256": "abc",
                     "evidenceDbSha256": "def", "inputInventory": [{"source": "official"}],
                     "gateCertification": {"selectedCoreOnlyFullyCertified": True},
                     "engineResult": {"card": {
                         "card_id": "ABC", "fingerprint": "fingerprint",
                         "current_legs": legs}}}
        line = json.dumps(selection) + "\n"
        grade = {"selectionStatus": "REPLAYED",
                 "selectionRowSha256": hashlib.sha256(line.encode()).hexdigest(),
                 "cardId": "ABC", "fingerprint": "fingerprint",
                 "grade": {"status": "GRADED_FINAL_BOXSCORES",
                           "hits": sum(goals), "legs": 3,
                           "result": "WIN" if all(goals) else "LOSS",
                           "playerResults": [{
                               **leg, "goals": hit,
                               "result": "HIT" if hit else "MISS",
                               "sourceUrl": "https://api-web.nhle.com/v1/gamecenter/1/boxscore"}
                               for leg, hit in zip(legs, goals)]}}
        return {"payload": selection, "lineSha256": hashlib.sha256(line.encode()).hexdigest()}, {"payload": grade}

    def test_real_grade_ledger_contract(self):
        old, old_g = self.fixture([1, 0, 1])
        new, new_g = self.fixture([1, 1, 1])
        r = compare({"2026-11-23": old}, {"2026-11-23": old_g},
                    {"2026-11-23": new}, {"2026-11-23": new_g})
        self.assertEqual(r["independentlyOfficiallyGradedPairs"], 1)
        self.assertEqual(r["oldWins"], 0)
        self.assertEqual(r["repairedWins"], 1)

    def test_mismatched_grade_hash_cannot_count_as_win(self):
        old, old_g = self.fixture([1, 1, 1])
        old_g["payload"]["selectionRowSha256"] = "wrong"
        r = compare({"2026-11-23": old}, {"2026-11-23": old_g},
                    {"2026-11-23": old}, {"2026-11-23": old_g})
        self.assertEqual(r["independentlyOfficiallyGradedPairs"], 0)
        self.assertIsNone(r["observedPairedWinImprovement"])


if __name__ == "__main__":
    unittest.main()
