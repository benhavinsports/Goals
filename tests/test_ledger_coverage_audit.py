import copy
import unittest

from nhl_true_blender_engine.ledger_coverage_audit import audit


class TestLedgerCoverageAudit(unittest.TestCase):
    def setUp(self):
        self.event = "nhl:game:2026020001:event:10"
        self.scorer = "nhl:player:8470001"
        self.goalie = "nhl:player:8470002"
        self.preview = {
            "season":"20262027","ledger_as_of":"2026-12-14T15:00:00Z",
            "events":{self.event:{"official_goal":{"scorer":self.scorer,"goalie":self.goalie},
                                  "source_archive_verified":True,"scouting":{}}},
            "cards":{
                self.scorer:{"name":"Skater","position":"C","official_handedness":{"hand":"L"},
                    "roles":{"skater":{"event_ids":[self.event],"scouting_coverage":{
                        "shooterArchetype":{"source_backed":1,"disputed":0,"not_documented":0,"sample_status":"goals_available"},
                        "goalieTarget":{"source_backed":0,"disputed":1,"not_documented":0,"sample_status":"goals_available"},
                        "finishingAction":{"source_backed":0,"disputed":0,"not_documented":1,"sample_status":"goals_available"}}}}},
                self.goalie:{"name":"Goalie","position":"G","roles":{"goalie":{"event_ids":[self.event],"scouting_coverage":{
                    "goalieTarget":{"source_backed":1,"disputed":0,"not_documented":0,"sample_status":"goals_available"}}}}}
            }
        }

    def test_states_and_links_are_reported_without_inference(self):
        result = audit(self.preview)
        scorer = result["profiles"][self.scorer+"|skater"]["fields"]
        self.assertEqual(scorer["shooterArchetype"],"populated")
        self.assertEqual(scorer["goalieTarget"],"conflicting")
        self.assertEqual(scorer["finishingAction"],"not_collected")
        self.assertEqual(scorer["edgeArea"],"not_collected")
        self.assertEqual(result["coverage"]["reconciliation_issues"],0)

    def test_missing_profile_link_is_reported(self):
        broken = copy.deepcopy(self.preview)
        broken["cards"][self.scorer]["roles"]["skater"]["event_ids"] = []
        result = audit(broken)
        self.assertTrue(any(row["kind"]=="scorer_profile_link_missing" for row in result["issues"]))

    def test_wrong_identity_and_unverified_archive_are_reported(self):
        broken = copy.deepcopy(self.preview)
        broken["events"][self.event]["official_goal"]["scorer"] = "nhl:player:8470009"
        broken["events"][self.event]["source_archive_verified"] = False
        result = audit(broken)
        kinds = {row["kind"] for row in result["issues"]}
        self.assertIn("event_identity_mismatch",kinds)
        self.assertIn("event_archive_unverified",kinds)
