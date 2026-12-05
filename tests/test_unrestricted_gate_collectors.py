import unittest
from copy import deepcopy

from unrestricted.gate_collectors import (
    GATE_SPECS,
    collect_gate_evidence,
    source_plan,
)


class IndependentGateCollectorTests(unittest.TestCase):
    def test_every_data_gate_has_its_own_source_plan(self):
        self.assertEqual([x.gate_id for x in GATE_SPECS],
                         [f"G{i}" for i in range(9)])
        plan = source_plan()
        self.assertEqual(set(plan), {f"G{i}" for i in range(9)})
        primary_sources = [spec["sources"][0]["source_id"] for spec in plan.values()]
        self.assertEqual(len(primary_sources), len(set(primary_sources)))
        for gate_id, spec in plan.items():
            self.assertGreaterEqual(len(spec["sources"]), 1, gate_id)
            self.assertTrue(spec["required_fields"], gate_id)
        # G9/G10 are decisions, not data collectors.
        self.assertNotIn("G9", plan)
        self.assertNotIn("G10", plan)

    def test_each_gate_calls_only_its_registered_sources(self):
        calls = []

        def adapter(source_id, required_fields):
            def collect(**request):
                calls.append((source_id, request))
                row = {field: "x" for field in required_fields}
                row["value"] = source_id
                return {
                    "records": [row],
                    "source_url": f"https://sources.example/{source_id}",
                    "observed_at": "2026-12-05T16:00:00Z",
                }
            return collect

        adapters = {
            source.source_id: adapter(source.source_id, gate.required_fields)
            for gate in GATE_SPECS for source in gate.sources
        }
        out = collect_gate_evidence(
            "2026-12-05", "projected", ["g1", "g2"], ["p1", "p2"], adapters
        )
        self.assertEqual(set(out), {f"G{i}" for i in range(9)})
        for gate in GATE_SPECS:
            expected = {source.source_id for source in gate.sources}
            actual = {row["_gate_source_id"] for row in out[gate.gate_id]["records"]}
            self.assertEqual(actual, expected)
            self.assertEqual(out[gate.gate_id]["status"], "EVIDENCE_COLLECTED")
        self.assertEqual({source_id for source_id, _ in calls},
                         {source.source_id for gate in GATE_SPECS for source in gate.sources})

    def test_one_source_failure_is_local_and_does_not_erase_other_gate_evidence(self):
        first = GATE_SPECS[0]
        second = GATE_SPECS[1]
        calls = []

        def broken(**request):
            calls.append("broken")
            raise RuntimeError("provider unavailable")

        def healthy(**request):
            calls.append("healthy")
            return {
                "records": [{
                    "game_id": "g1", "team": "T", "player_id": "p1",
                    "position": "C", "line": 1, "goalie_id": "goalie",
                    "lineup_status": "EXPECTED",
                }],
                "source_url": "https://sources.example/healthy",
                "observed_at": "2026-12-05T16:00:00Z",
            }

        adapters = {
            first.sources[0].source_id: broken,
            second.sources[0].source_id: healthy,
        }
        out = collect_gate_evidence("2026-12-05", "projected", ["g1"], ["p1"], adapters)
        self.assertEqual(out["G0"]["status"], "NO_SOURCE_ADAPTERS")
        self.assertEqual(len(out["G0"]["source_errors"]), 2)
        self.assertEqual(out["G1"]["status"], "EVIDENCE_COLLECTED")
        self.assertEqual(out["G1"]["records"][0]["player_id"], "p1")
        self.assertEqual(calls, ["broken", "healthy"])

    def test_adapter_receives_only_slate_identity_not_another_gates_payload(self):
        seen = []

        def adapter(**request):
            seen.append(deepcopy(request))
            request["game_ids"].append("mutated")
            return {"records": [], "status": "EMPTY"}

        source_id = GATE_SPECS[0].sources[0].source_id
        out = collect_gate_evidence(
            "2026-12-05", "confirmed", ["g1"], ["p1"], {source_id: adapter}
        )
        self.assertEqual(seen[0], {
            "slate_date": "2026-12-05", "stage": "confirmed",
            "game_ids": ["g1"], "player_ids": ["p1"], "as_of": None,
        })
        self.assertEqual(out["G0"]["records"], [])
        self.assertEqual(out["G0"]["status"], "SOURCES_CHECKED_NO_RECORDS")
        self.assertEqual(out["G1"]["status"], "NO_SOURCE_ADAPTERS")


    def test_incomplete_gate_record_is_retained_as_partial_not_converted_to_failure(self):
        source_id = GATE_SPECS[0].sources[0].source_id
        out = collect_gate_evidence(
            "2026-12-05", "projected", ["g1"], ["p1"],
            {source_id: lambda **_: {
                "records": [{"goalie_id": "goalie1"}],
                "source_url": "https://sources.example/g0",
                "observed_at": "2026-12-05T16:00:00Z",
            }},
        )
        self.assertEqual(out["G0"]["status"], "EVIDENCE_COLLECTED_PARTIAL")
        self.assertEqual(out["G0"]["records"][0]["_gate_missing_fields"],
                         ["finishing_action", "goal_event_id", "goalie_target",
                          "shooter_hand", "shooter_position"])
        self.assertFalse(out["G0"]["records"][0]["_gate_record_complete"])

    def test_records_require_a_source_receipt(self):
        source_id = GATE_SPECS[0].sources[0].source_id
        out = collect_gate_evidence(
            "2026-12-05", "projected", ["g1"], ["p1"],
            {source_id: lambda **_: {"records": [{"goalie_id": "goalie1"}]}},
        )
        self.assertEqual(out["G0"]["records"], [])
        self.assertIn("records require an HTTPS source_url", out["G0"]["source_errors"][0]["error"])


if __name__ == "__main__":
    unittest.main()
