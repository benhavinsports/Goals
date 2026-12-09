import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from unrestricted import alignment_g0_g6 as ag
from unrestricted.nhl_recap_evidence import extract
from unrestricted.run_from_nhl import execute
from test_unrestricted_g0_g6_review import inputs, DAY, OBS, ASOF


class AlignmentRuntimeTests(unittest.TestCase):
    def test_regular_executor_uses_current_alignment_without_review_flag(self):
        fixture, roster = inputs()
        slate = fixture["games"][0]
        goals = [dict(x, observed_at=OBS) for x in fixture["historicalOfficialPbpEvents"]]
        capture = dict(date=DAY, observed_at=ASOF, official_schedule=[dict(slate, observed_at=OBS)],
                       scheduled_game_ids=[slate["game_id"]], historicalOfficialPbpEvents=goals,
                       missing_from_source=[], collection_errors=[])
        evidence = dict(date=DAY, mode="projected", games=[slate], roster=roster,
                        opportunities=fixture["opportunities"], deployments=fixture["deployments"])
        with TemporaryDirectory() as root, patch("unrestricted.run_from_nhl.collect_handedness",
                                                  return_value={"observed_at":ASOF}), patch(
            "unrestricted.run_from_nhl.collect_edge_goalie_zones",
            return_value=(fixture["edge_goalie_zones"], {})):
            result = execute(capture, evidence, "projected", Path(root))
            ledger = json.loads(Path(root, "ledger.json").read_text())
        self.assertEqual(ledger["g0_g6_alignment"],ag.VERSION)
        self.assertFalse(ledger["stop_after_g6"])
        self.assertEqual(result["gate_trace"]["G0"]["records"][0]["selected_shot_origin_zone"],"high_slot")
        self.assertTrue(result["gate_trace"]["G7"]["records"])
        self.assertTrue(result["gate_trace"]["G9"]["records"])
        self.assertIn("G10",result["gate_trace"])
        self.assertEqual(result["official_input_capture"]["g0_g6_alignment"],ag.VERSION)

    def test_recap_adds_explicit_release_lane_and_style_not_from_shot_label(self):
        html = """<div class="oc-c-markdown-stories">
        <p>Example skated into the middle lane and scored at 7:45 of the second period with a wrist shot from the high slot over the glove.</p></div>"""
        event=dict(gameId="test",eventId="56",date="2026-12-05",shooterId=1,goalieId=2,
                   emptyNet=False,scorer_last_name="Example",period=2,time_in_period="07:45",
                   shooterPosition="D",officialShotType="wrist",shot_origin_xy=[56,0])
        [row]=extract(html,[event],"https://example.invalid",OBS)
        self.assertEqual((row["shotOriginZone"],row["shooterArchetype"]),
                         ("high_slot","mobile_defenseman_stepping_inside"))
        self.assertEqual((row["goalieTarget"],row["finishingAction"]),("glove_side","wrist"))
        [row]=extract(html,[dict(event,shot_origin_xy=[82,2])],"https://example.invalid",OBS)
        self.assertTrue(row["zoneBoundary"])
        no_lane=html.replace(" from the high slot","").replace("skated into the middle lane and ","")
        [row]=extract(no_lane,[event],"https://example.invalid",OBS)
        self.assertNotIn("shotOriginZone",row)
        self.assertNotIn("shooterArchetype",row)


if __name__ == "__main__":
    unittest.main()
