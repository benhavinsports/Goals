"""Guard the sole production selector against the retired G9 path."""
from pathlib import Path
import unittest
from unrestricted.run_g0_g10 import scorer_goal_zone_alignment, resolve_collectively
from unrestricted.unrestricted_blender import grade_core


def route(i, own_target="glove_side", own_action="snap", shot_origin=(72, 8)):
    own = dict(gameId=f"own-{i}", eventId="10", goalieTarget=own_target,
               finishingAction=own_action, shot_origin_xy=shot_origin)
    concession = dict(gameId=f"conceded-{i}", eventId="20", goalieTarget="glove_side",
                      finishingAction="snap", shot_origin_xy=(73, -8))
    return dict(action="snap", target="glove_side", unit="EV:F1", origin="", creation="",
                scorer_goals=[own], goalie_goals=[concession], defense_goals=[],
                creation_goals=[], setup_player_ids=[],
                scorer_goal_zones=["inner_slot"], goalie_conceded_goal_zones=["inner_slot"],
                facts=dict(shooting_orientation=True, deployment=True, independent_recipient=True))


class NoRetiredSelector(unittest.TestCase):
    def test_runnable_legacy_module_removed(self):
        directory = Path(__file__).resolve().parents[1] / "unrestricted"
        self.assertFalse((directory / "run_g0_g10_legacy.py").exists())
        self.assertNotIn("if __name__", (directory / "unrestricted_blender.py").read_text())

    def test_aggregate_zone_overlap_cannot_pass_wrong_target_or_wrong_action(self):
        for r in (route(1, own_target="blocker_side"), route(1, own_action="wrist")):
            self.assertEqual(scorer_goal_zone_alignment(r)["status"], "UNKNOWN")
        self.assertEqual(scorer_goal_zone_alignment(route(1, shot_origin=(48, 20)))["status"], "CONTRADICTED")

    def test_aligned_evidence_records_exact_credited_goals(self):
        z = scorer_goal_zone_alignment(route(1))
        self.assertEqual(z["status"], "ALIGNED")
        self.assertEqual(z["matched_zone_receipts"], [
            {"basis":"pbp_goal_origin", "zone":"inner_slot",
             "scorer_events":[("own-1","10")], "concession_events":[("conceded-1","20")]}])

    def test_three_exact_routes_resolve_in_either_window(self):
        players = [dict(game_id=str(i), player_id=str(i)) for i in range(3)]
        pairs = [(p, route(i), dict(scorer_owned_goal_events=[[f"own-{i}","10"]],
                                  goalie_concession_events=[[f"conceded-{i}","20"]]))
                 for i,p in enumerate(players)]
        for whole in (False, True):
            self.assertEqual(resolve_collectively(players, pairs, lambda *_, **kw:None,
                                                  whole_slate=whole), players)

    def test_grading_of_frozen_cards_is_unchanged(self):
        card = [{"player_id":str(i), "player":f"Player {i}"} for i in range(3)]
        self.assertEqual(grade_core(card, ["0","1","2"])["grade"], "WIN")
        self.assertEqual(grade_core(card, ["0","1"])["grade"], "LOSS")
