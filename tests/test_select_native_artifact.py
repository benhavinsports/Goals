import hashlib
import unittest
from scripts.select_native_artifact import select_artifacts, verify_archive


RID = 53130242695
HEAD = "f0e95a4cb3c6e659e6d108b447e77dfdf238bfd3"
ATTEMPT1 = {"run_started_at": "2027-01-01T11:11:38Z", "updated_at": "2027-01-01T11:13:38Z"}
ATTEMPT2 = {"run_started_at": "2027-01-01T15:45:08Z", "updated_at": "2027-01-01T15:46:52Z"}


def artifact(aid, kind, created, **extra):
    return {"id": aid, "name": f"nhl-blender-{kind}-2027-01-01-{RID}",
            "created_at": created, "expired": False,
            "workflow_run": {"id": RID, "head_sha": HEAD}} | extra


ROWS = [
    artifact(18410700421, "isolated", "2027-01-01T15:46:45Z"),
    artifact(18410361109, "inputs", "2027-01-01T15:46:46Z"),
    artifact(18397778189, "isolated", "2027-01-01T11:13:29Z"),
    artifact(18396929360, "inputs", "2027-01-01T11:13:31Z"),
]


class SelectionTest(unittest.TestCase):
    def test_rerun_duplicate_names_resolved_to_attempt(self):
        for order in (ROWS, list(reversed(ROWS))):
            result, inputs = select_artifacts(ATTEMPT2, order, RID, HEAD)
            self.assertEqual((result["id"], inputs["id"]), (18410700421, 18410361109))

    def test_prior_attempt_is_deterministic(self):
        result, inputs = select_artifacts(ATTEMPT1, ROWS, RID, HEAD)
        self.assertEqual((result["id"], inputs["id"]), (18397778189, 18396929360))

    def test_ordinary_manifest(self):
        result, inputs = select_artifacts(ATTEMPT1, ROWS[2:], RID, HEAD)
        self.assertEqual((result["id"], inputs["id"]), (18397778189, 18396929360))

    def test_only_stale_output_rejected(self):
        with self.assertRaises(ValueError):
            select_artifacts(ATTEMPT2, ROWS[2:], RID, HEAD)

    def test_duplicate_in_same_attempt_fails_closed(self):
        with self.assertRaises(ValueError):
            select_artifacts(ATTEMPT2, ROWS + [dict(ROWS[0], id=99999)], RID, HEAD)

    def test_duplicate_same_attempt_inputs_fail_closed(self):
        with self.assertRaises(ValueError):
            select_artifacts(ATTEMPT2, ROWS + [dict(ROWS[1], id=99999)], RID, HEAD)

    def test_wrong_head_and_expired_excluded(self):
        extra = [dict(ROWS[0], id=9999, expired=True),
                 dict(ROWS[0], id=9998, workflow_run={"id": RID, "head_sha": "wrong"})]
        result, inputs = select_artifacts(ATTEMPT2, ROWS + extra, RID, HEAD)
        self.assertEqual((result["id"], inputs["id"]), (18410700421, 18410361109))

    def test_digest_match_and_mismatch(self):
        raw = b"artifact bytes"
        digest = "sha256:" + hashlib.sha256(raw).hexdigest()
        self.assertEqual(verify_archive({"id": 1, "digest": digest}, raw), digest)
        with self.assertRaises(ValueError):
            verify_archive({"id": 1, "digest": digest}, b"other")
