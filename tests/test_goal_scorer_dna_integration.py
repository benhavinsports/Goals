import copy
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from unrestricted.goal_scorer_dna import evaluate, write


class GoalScorerDNAIntegrationTest(unittest.TestCase):
    def setUp(self):
        day, cutoff = "2026-12-19", "2026-12-19T17:30:00Z"
        self.ledger = {"as_of": cutoff, "slate": {"date": day}, "games": [
            {"game_id": "10", "date": day, "start_utc": "2026-12-19T18:00:00Z",
             "home_team": "FLA", "away_team": "CGY", "away_goalie": "30"},
        ]}
        self.native = {"engine": "unrestricted-g0-g10", "date": day, "as_of": cutoff,
                       "pregame": True, "mode": "projected", "games": [{"game_id": "10"}],
                       "matchup_survivors": [["10", "1"]],
                       "core": [{"game_id": "10", "player_id": "1"}],
                       "gate_trace": {
                           "G0": {"records": [{"game_id": "10", "attacking_side": "home", "target_goalie": "30"}]},
                           "G1": {"records": [{"game_id": "10", "team": "FLA", "eligible_player_ids": ["1", "2"]}]},
                           **{gate: {"records": [{"game_id": "10", "player_id": pid, "decision": "PASS"} for pid in pids]}
                              for gate, pids in (("G2", ["1", "2"]), ("G3", ["1", "2"]), ("G4", ["1"]), ("G8", ["1"]))},
                       }}

    def test_alternate_can_replace_native_without_mutating_card_or_claiming_native_pass(self):
        original = copy.deepcopy(self.native)
        with patch("unrestricted.goal_scorer_dna.align",
                   side_effect=lambda *a, **kw: [{"depth": 5}] if kw["player"] == "2" else []):
            report = evaluate(self.ledger, [], self.native)
        self.assertEqual(self.native, original)
        self.assertEqual(report["baseline_g9"], [("10", "1")])
        self.assertEqual(report["dna_g9"], [("10", "2")])
        self.assertTrue(report["evidence"]["10"]["2"][0]["alternate_route_not_a_native_gate_pass"])
        self.assertFalse(report["publishable"])
        self.assertNotIn("core", report)
        self.assertNotIn("engine", report)

    def test_rejects_stale_trace_and_games_already_underway(self):
        for patch_fields in ({"pregame": False}, {"as_of": "wrong"}, {"input_sha256": "bad"}):
            with self.subTest(patch_fields=patch_fields), self.assertRaises(ValueError):
                evaluate(self.ledger, [], {**self.native, **patch_fields})
        self.ledger["games"][0]["start_utc"] = self.ledger["as_of"]
        with self.assertRaises(ValueError):
            evaluate(self.ledger, [], self.native)

    def test_output_never_overwrites_a_saved_card(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "saved.json"
            path.write_text("original")
            with self.assertRaises(FileExistsError):
                write({"publishable": False}, path)
            self.assertEqual(path.read_text(), "original")


if __name__ == "__main__":
    unittest.main()
