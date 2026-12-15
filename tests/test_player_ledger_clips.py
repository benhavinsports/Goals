import unittest

from nhl_true_blender_engine.player_ledger_clips import annotation, index
from nhl_true_blender_engine.player_ledger import build


class GoalClipEvidence(unittest.TestCase):
    url = "https://www.nhl.com/video/mtl-wpg-test-6400000000112"
    goal = {"gameId":"2026020182", "eventId":34, "shooterId":"10", "goalieId":"20",
            "date":"2026-10-25", "shooterName":"Test Scorer", "emptyNet":False,
            "clip":"https://nhl.com/video/mtl-wpg-test-6400000000112"}

    def test_named_scorer_and_event_link_required(self):
        text = "Test Scorer tips it in at the doorstep."
        row = annotation(self.goal, self.url, text)
        self.assertEqual(row["eventId"], 34)
        self.assertEqual(row["shooterArchetype"], "net_front_redirector")
        self.assertEqual(row["finishingAction"], "deflection")
        self.assertNotIn("goalieTarget", row)
        self.assertEqual(annotation(self.goal, self.url.replace("0112", "1112"), text), {})
        self.assertEqual(annotation(self.goal, self.url, "Other Player shoots past Test Scorer."), {})

    def test_empty_net_clip_still_sources_shooter_fields_without_inventing_a_goalie_target(self):
        goal = {**self.goal, "emptyNet": True, "goalieId": None}
        caption = "Test Scorer drives down the middle and fires a wrist shot from the high slot into the empty net."
        row = annotation(goal, self.url, caption)
        self.assertEqual(row["finishingAction"], "wrist")
        self.assertEqual(row["edgeArea"], "high_slot")
        self.assertEqual(row["shooterArchetype"], "puck_carrying_middle_lane_finisher")
        self.assertNotIn("goalieTarget", row)
        self.assertEqual(row["goalieId"], "")
        d = build({}, {}, {}, {}, {
            "players": {"10": {"firstName": {"default": "Test"}, "lastName": {"default": "Scorer"}, "positionCode": "C"}},
            "skaters": {"10": [goal]}, "goalies": {},
            "clip_annotations": index({"annotations": [row]}),
        })
        event = d["skaters"]["10"]["joined_goal_events"][0]
        self.assertEqual(event["finishingAction"], "wrist")
        self.assertEqual(event["edgeArea"], "high_slot")
        self.assertEqual(event["shooterArchetype"], "puck_carrying_middle_lane_finisher")
        self.assertNotIn("goalieTarget", event)
    def test_target_not_inherited_from_rebound_save(self):
        row = annotation(self.goal, self.url, "Test Scorer buries the rebound after a glove-side save.")
        self.assertEqual(row["shooterArchetype"], "rebound_finisher")
        self.assertNotIn("goalieTarget", row)

    def test_explicit_target_and_origin_are_distinct(self):
        row = annotation(self.goal, self.url, "Test Scorer fires a wrist shot from the high slot past his glove.")
        self.assertEqual(row["goalieTarget"], "glove_side")
        self.assertEqual(row["edgeArea"], "high_slot")
        self.assertEqual(row["finishingAction"], "wrist")

    def test_between_the_irons_does_not_identify_a_goalie_pocket(self):
        goal = {
            **self.goal,
            "shooterName": "Isaac Howard",
            "clip": "https://nhl.com/video/det-edm-howard-scores-ppg-against-michal-postava-6407451895112",
            "gameId": "2026020187",
            "eventId": 859,
            "shooterId": "8483455",
            "goalieId": "8485545",
        }
        url = goal["clip"]
        row = annotation(
            goal,
            url,
            "Isaac Howard sets up in the circle and rips a snap shot in between the irons for a power-play goal.",
        )
        self.assertNotIn("goalieTarget", row)
        self.assertEqual(row["finishingAction"], "snap")
        self.assertEqual(row["source"], url)
        self.assertEqual(row["eventId"], 859)

    def test_card_carries_identical_clip_evidence_for_shooter_and_goalie(self):
        text = "Test Scorer fires a wrist shot from the high slot past his glove."
        row = annotation(self.goal, self.url, text)
        d = build({}, {}, {}, {}, {
            "players":{"10":{"firstName":{"default":"Test"},"lastName":{"default":"Scorer"},"positionCode":"C"},
                       "20":{"firstName":{"default":"Test"},"lastName":{"default":"Goalie"},"positionCode":"G"},
                       "30":{"firstName":{"default":"No"},"lastName":{"default":"Goals"},"positionCode":"D"}},
            "skaters":{"10":[self.goal]}, "goalies":{"20":[self.goal]},
            "clip_annotations":index({"annotations":[row]}),
        })
        self.assertEqual(d["skaters"]["30"]["official_goal_events"], [])
        for kind, pid in (("skaters", "10"), ("goalies", "20")):
            event = d[kind][pid]["joined_goal_events"][0]
            self.assertEqual(event["ledgerTargetSource"], self.url)
            self.assertEqual(event["goalieTarget"], "glove_side")


if __name__ == "__main__":
    unittest.main()
