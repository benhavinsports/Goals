import unittest
from unrestricted.g9_approaches import families, tally


class GateNineTests(unittest.TestCase):
    def setUp(self):
        self.pool = {str(i): {str(10+i): ({1}, False)} for i in range(3)}
        self.groups = [[(1, 1)]] * 5

    def test_manifest(self):
        rules = families()
        self.assertEqual([len(g) for g in rules], [7200, 5540, 4016, 256, 148])
        self.assertEqual(len(set().union(*rules)), 17160)
        for group in rules:
            self.assertTrue(all(0 < t <= m.bit_count() and m < 2**20 for m, t in group))

    def test_abstentions_do_not_veto_a_unique_leader(self):
        groups = self.groups[:3] + [[(2, 1)]] * 2
        self.assertEqual(tally(self.pool, groups)["approved"],
                         (("0", "10"), ("1", "11"), ("2", "12")))
        groups[2] = [(2, 1)]
        self.assertTrue(tally(self.pool, groups)["approved"])
        self.assertTrue(tally(self.pool, groups[1:]+[[(2, 1)]])["approved"])
        self.assertFalse(tally(self.pool, [[(2, 1)]] * 5)["approved"])

    def test_unique_plurality_and_tie(self):
        self.pool["0"] = {str(20+i): ({1 << i}, False) for i in range(4)}
        for i in ("1", "2"):
            self.pool[i] = {str(10 + int(i)): ({15}, False)}
        groups = [[(bit, 1)] for bit in (1, 2, 4, 8, 8)]
        result = tally(self.pool, groups)
        self.assertEqual(result["approved"][0], ("0", "23"))
        self.assertEqual(result["approved"], tally(self.pool, groups[::-1])["approved"])
        groups[0] = [(2, 1)]
        self.assertFalse(tally(self.pool, groups)["approved"])

    def test_no_oversized_fill_or_duplicate_identity(self):
        self.pool["3"] = {"13": ({1}, False)}
        self.assertFalse(tally(self.pool, self.groups)["approved"])
        del self.pool["3"]
        self.pool["2"] = {"10": ({1}, False)}
        self.assertFalse(tally(self.pool, self.groups)["approved"])

    def test_no_combining_different_routes(self):
        self.pool["0"] = {"10": ({1, 2}, False)}
        for i in ("1", "2"):
            self.pool[i] = {str(10 + int(i)): ({3}, False)}
        self.assertFalse(tally(self.pool, [[(3, 2)]] * 5)["approved"])

    def test_tied_trios_abstain(self):
        self.pool["0"]["15"] = ({2}, False)
        for i in ("1", "2"):
            self.pool[i] = {str(10 + int(i)): ({3}, False)}
        result = tally(self.pool, [[(1, 1), (2, 1)]] * 5)
        self.assertTrue(all(not g["vote"] and g["complete"] == 2 for g in result["groups"]))

    def test_dual_strength_resolves_contested_game_only(self):
        self.pool["0"]["15"] = ({1}, True)
        self.assertEqual(tally(self.pool, self.groups)["approved"],
                         (("0", "15"), ("1", "11"), ("2", "12")))
        self.pool["0"]["10"] = ({1}, True)
        self.assertFalse(tally(self.pool, self.groups)["approved"])

    def test_dual_strength_cannot_promote_nonqualifier(self):
        self.pool["0"]["15"] = ({2}, True)
        self.assertEqual(tally(self.pool, self.groups)["approved"][0], ("0", "10"))


class ProjectedHandoffTests(unittest.TestCase):
    def setUp(self):
        stamp = "2026-01-01T12:00:00Z"
        self.goal = dict(gameId="1", eventId="3", shooterId="4", goalieId="8",
                         date="2026-01-01", strength="EV", finishingAction="wrist",
                         type="goal", credited=True, assistIds=[5], source="pbp", published_at=stamp)
        self.ledger = dict(slate={"date": "2026-01-02"}, as_of="2026-01-02T10:00:00Z",
                           games=[dict(game_id="7", start_utc="2026-01-02T18:00:00Z")],
                           historicalOfficialPbpEvents=[self.goal])
        self.roster = [dict(game_id="7", team="T", player_id=i, projected_units=["EV:F1"],
                            source="lineup", published_at=stamp) for i in ("4", "5")]

    def project(self):
        from unrestricted.run_from_nhl import projected_routes_with_handoff
        return projected_routes_with_handoff(self.ledger, self.roster)

    def test_missing_target_stays_unknown(self):
        plays, roles = self.project()
        self.assertEqual((len(plays), len(roles)), (1, 1))
        self.assertIsNone(plays[0]["goalie_target"])
        self.assertTrue(plays[0]["historical_target_missing"])

    def test_keep_established_routes_unchanged(self):
        self.ledger["historicalOfficialPbpEvents"].append(dict(self.goal, eventId="6", goalieTarget="five_hole"))
        plays, roles = self.project()
        self.assertEqual([x["goalie_target"] for x in plays], ["five_hole"])
        self.assertEqual(len(roles), 1)

    def test_missing_target_needs_sourced_strength_and_current_assister(self):
        for change in [dict(strength=None), dict(strength="PP"), dict(assistIds=[4]),
                       dict(assistIds=[9]), dict(date="2026-01-02"), dict(credited=False)]:
            self.ledger["historicalOfficialPbpEvents"] = [dict(self.goal, **change)]
            self.assertEqual(self.project(), ([], []))


class UnifiedGateNineTests(unittest.TestCase):
    def test_no_assister_pair_required(self):
        from unittest.mock import patch
        from unrestricted import g9_approaches as g
        players = [dict(game_id=str(i), player_id=str(10+i)) for i in range(3)]
        with patch.object(g, "families", return_value=[[(1, 1)]] * 5), \
             patch.object(g, "route_masks", return_value=[(1, "EV")]):
            report = g.evaluate(players, [], [], "2026-01-01", None)
        self.assertEqual(len(report["approved"]), 3)
        self.assertEqual(len(report["coverage"]), 3)

    def test_dna_fields_are_event_specific(self):
        from unrestricted.g9_approaches import ledger_event
        event = dict(gameId=1, eventId=2, shooterId=3, goalieId=4,
                     date="2026-01-01", strength="EV",
                     ledgerRejectedLegacyFields=["goalieTarget"])
        history = {("1","2","3","4"): (event["date"],
                  ("rebound_finisher","left","snap","r_point","pp","glove_side","",""))}
        new = ledger_event(event, history, set())
        self.assertEqual(new["strength"], "EV")
        self.assertEqual(new["shooterArchetype"], "rebound_finisher")
        self.assertNotIn("goalieTarget", new)
        for field in ("shooterId", "goalieId", "eventId", "gameId", "date"):
            other = dict(event, **{field: 9})
            self.assertEqual(ledger_event(other, history, set()), other)

    def test_dashboard_uses_only_issued_card(self):
        import json, tempfile, textwrap
        from pathlib import Path
        from unittest.mock import patch
        source = (Path(__file__).resolve().parents[1] / ".github/workflows/deploy-pages.yml").read_text()
        block = source.split("Build Goals dashboard from saved native output only", 1)[1]
        code = textwrap.dedent(block.split("<<'PY'\n", 1)[1].split("\n          PY", 1)[0])
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            day = "2026-12-21"
            record = dict(date=day, verified=True, certified=True, engine="unrestricted-g0-g10",
                          source_commit="commit", source_workflow_run_id="1", core=["issued"])
            for group in ("cards", "progress"):
                (root/"unrestricted"/group).mkdir(parents=True)
            card = root/"unrestricted/cards"/(day+".json")
            late = root/"unrestricted/progress"/(day+".json")
            late.write_text(json.dumps(dict(record, trigger_event="schedule", core=["other"],
                                              games_covered=4, games_scheduled=4)))
            def build():
                with patch("pathlib.Path", side_effect=lambda name: root/name):
                    exec(code, {})
                return json.loads((root/"site/data/unrestricted-core.json").read_text())
            self.assertEqual(build()["core"], [])
            card.write_text(json.dumps(record))
            self.assertEqual(build()["core"], ["issued"])
            self.assertEqual(json.loads((root/"site/data/unrestricted-history.json").read_text())[0]["core"], ["issued"])
