"""Regression checks for execution identity only; no scoring changes."""
import unittest
from datetime import datetime, timezone
from unittest.mock import patch
from pathlib import Path
from unrestricted.execution_lock import (ENGINE, VERSION, GATES, RUNNER,
    assert_live_date, verify_runner, verify_result)


class ExecutionLockTests(unittest.TestCase):
    def test_current_date_eastern(self):
        now = datetime(2026, 12, 16, 2, tzinfo=timezone.utc)
        assert_live_date("2026-12-15", now=now)
        with self.assertRaises(ValueError):
            assert_live_date("2026-12-16", now=now)

    def test_authorized_runner(self):
        receipt = verify_runner(RUNNER)
        self.assertEqual(receipt["version"], VERSION)
        self.assertEqual(len(receipt["runner_sha256"]), 64)
        with self.assertRaises(RuntimeError):
            verify_runner(RUNNER.parents[1] / "run_true_blender.py")

    def test_native_result_unchanged(self):
        receipt = verify_runner(RUNNER)
        result = {"engine": ENGINE, "date": "2026-12-16", "stage": "projected",
                  "gate_trace": {f"G{i}": {"responsibility": name, "records": []}
                                 for i, name in enumerate(GATES)},
                  "core": [{"player_id": "example"}]}
        core = result["core"]
        verify_result(result, "2026-12-16", "projected", receipt)
        self.assertIs(result["core"], core)
        self.assertEqual(result["execution_version_receipt"], receipt)
        for field, wrong in (("engine", "retired"), ("date", "2026-12-15"),
                             ("stage", "confirmed"), ("gate_trace", {})):
            with self.subTest(field=field), self.assertRaises(RuntimeError):
                verify_result({**result, field: wrong}, "2026-12-16", "projected", receipt)
