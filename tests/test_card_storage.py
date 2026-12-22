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
