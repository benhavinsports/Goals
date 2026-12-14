import copy
import unittest

import test_ledger_scouting_receipts
from nhl_true_blender_engine.ledger_profile_compiler import compile_cards
from nhl_true_blender_engine.ledger_scouting_receipts import join


class TestProfileCompiler(unittest.TestCase):
    def setUp(self):
        setup = test_ledger_scouting_receipts.TestScoutingReceipts()
        setup.setUp()
        self.snapshot, self.archive, self.first = setup.snapshot, setup.manifest, setup.first
        self.archive["ledger_as_of"] = self.snapshot["as_of"]
        self.snapshot["skaters"]["8470001"]["name"] = "Example Skater"
        self.snapshot["goalies"]["8470002"]["name"] = "Example Goalie"
        self.snapshot["skaters"]["8470003"] = {"name":"No Goal Sample","player_id":8470003,"official_goal_events":[]}

    def render(self, datasets):
        scouting = join(self.snapshot, self.archive, datasets)
        return compile_cards(self.snapshot, scouting, self.archive)

    def test_one_event_is_shared_by_both_roles_not_double_counted(self):
        cards = self.render(self.first)
        self.assertEqual(cards["coverage"]["credited_goals"], 1)
        self.assertEqual(cards["coverage"]["archive_verified_goals"], 1)
        skater = cards["cards"]["nhl:player:8470001"]
        goalie = cards["cards"]["nhl:player:8470002"]
        self.assertEqual(skater["name"], "Example Skater")
        self.assertEqual(skater["roles"]["skater"]["event_ids"], goalie["roles"]["goalie"]["event_ids"])
        self.assertEqual(goalie["roles"]["goalie"]["scouting_coverage"]["goalieTarget"]["source_backed"], 1)

    def test_disagreement_and_absent_sample_are_not_confirmed_values(self):
        datasets = copy.deepcopy(self.first)
        row = datasets["clip"]["annotations"][0]
        datasets["clip"]["annotations"].append(dict(row, goalieTarget="blocker"))
        output = self.render(datasets)
        coverage = output["cards"]["nhl:player:8470002"]["roles"]["goalie"]["scouting_coverage"]
        self.assertEqual(coverage["goalieTarget"]["disputed"], 1)
        self.assertEqual(coverage["goalieTarget"]["documented_values"], [])
        self.assertEqual(coverage["finishingAction"]["not_documented"], 1)
        empty = output["cards"]["nhl:player:8470003"]["roles"]["skater"]["scouting_coverage"]
        self.assertEqual(empty["finishingAction"]["sample_status"], "no_credited_goal_sample")

    def test_rejects_mixed_snapshot_and_changed_note(self):
        scouting = join(self.snapshot, self.archive, self.first)
        bad_archive = dict(self.archive, ledger_as_of="some other snapshot")
        with self.assertRaisesRegex(ValueError, "same Ledger snapshot"):
            compile_cards(self.snapshot, scouting, bad_archive)
        self.archive["ledger_as_of"] = self.snapshot["as_of"]
        scouting["observations"][0]["raw_value"]["goalieTarget"] = "different"
        with self.assertRaisesRegex(ValueError, "hash mismatch"):
            compile_cards(self.snapshot, scouting, self.archive)
