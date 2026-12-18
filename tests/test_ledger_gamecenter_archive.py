from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from nhl_true_blender_engine.ledger_gamecenter_archive import archive, put_blob
from nhl_true_blender_engine.ledger_identity_evidence import build
from test_ledger_identity_evidence import fixture


def game_body(*, scorer=8470001, event=10, game=2026020001, state="OFF"):
    payload = {
        "id": game, "gameDate": "2026-10-01", "gameState": state,
        "awayTeam": {"id": 1, "score": 0}, "homeTeam": {"id": 2, "score": 1},
        "plays": [{
            "typeDescKey": "goal", "eventId": event, "timeInPeriod": "02:03",
            "periodDescriptor": {"number": 1, "periodType": "REG"},
            "details": {"scoringPlayerId": scorer, "goalieInNetId": 8470002, "eventOwnerTeamId": 2},
        }],
    }
    return (json.dumps(payload, indent=2) + "\n").encode()


class TestGamecenterArchive(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.directory = Path(temp.name) / "archive"
        self.bundle = build(fixture())

    def test_archive_matches_and_preserves_exact_response_bytes(self):
        body = game_body()
        uris = []
        def download(uri):
            uris.append(uri)
            return body
        result = archive(self.bundle, self.directory, download)
        observation = result["games"]["2026020001"]
        self.assertEqual(uris, ["https://api-web.nhle.com/v1/gamecenter/2026020001/play-by-play"])
        self.assertEqual((self.directory / observation["raw_payload_reference"]).read_bytes(), body)
        self.assertEqual(observation["raw_payload_sha256"], sha256(body).hexdigest())
        self.assertEqual(result["coverage"]["receipts_matched"], 1)
        self.assertEqual(result["source_capture_scope"], "later_retrieval_not_original_ledger_observation")
        self.assertIsNone(self.bundle["receipts"][0]["retrieved_at"])
        self.assertEqual(result, json.loads((self.directory / "manifest.json").read_bytes()))
        with self.assertRaises(FileExistsError):
            archive(self.bundle, self.directory, download)

    def test_correction_remains_visible_and_does_not_change_ledger(self):
        result = archive(self.bundle, self.directory, lambda _: game_body(scorer=8470003))
        link = next(iter(result["ledger_receipt_links"].values()))
        self.assertEqual(link["conflicting_fields"], ["scorer"])
        self.assertEqual(link["upstream_normalized_value"]["scorer"], "nhl:player:8470003")
        self.assertEqual(self.bundle["receipts"][0]["normalized_value"]["scorer"], "nhl:player:8470001")

    def test_missing_event_is_not_a_match(self):
        result = archive(self.bundle, self.directory, lambda _: game_body(event=11))
        self.assertEqual(result["coverage"]["receipts_not_in_response"], 1)
        self.assertEqual(result["coverage"]["receipts_matched"], 0)

    def test_wrong_game_and_live_game_cannot_be_used(self):
        for filename, body in (("wrong", game_body(game=2026020002)), ("live", game_body(state="LIVE"))):
            result = archive(self.bundle, self.directory.with_name(filename), lambda _: body)
            self.assertEqual(result["coverage"]["games_captured"], 0)
            self.assertEqual(result["coverage"]["receipts_unchecked"], 1)
            self.assertIn("error", result["games"]["2026020001"])

    def test_blob_is_content_addressed_and_tamper_evident(self):
        self.directory.mkdir()
        digest = put_blob(self.directory, b"sample")
        self.assertEqual(put_blob(self.directory, b"sample"), digest)
        (self.directory / digest).write_bytes(b"tampered")
        with self.assertRaisesRegex(ValueError, "hash mismatch"):
            put_blob(self.directory, b"sample")
