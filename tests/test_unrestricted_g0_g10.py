"""Guard the sole production selector against the retired G9 path."""
from pathlib import Path
from datetime import datetime, timezone
import unittest
from unrestricted.run_g0_g10 import scorer_goal_zone_alignment, resolve_collectively, saved_player_hand, credited_creation_goal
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

class SavedHandTests(unittest.TestCase):
    def test_lundell_scouting_receipt_fills_empty_permanent_hand(self):
        as_of = datetime(2026, 12, 12, 19, 29, 48, tzinfo=timezone.utc)
        source = "https://api.nhle.com/stats/rest/en/skater/bios"
        scouting = {"hands": [{"hand": "L", "source": source,
                              "published_at": "2026-12-12T08:28:18Z"}]}
        hand, proof = saved_player_hand({"position":"C"}, None, scouting, {}, as_of)
        self.assertEqual(hand, "L")
        self.assertEqual(proof["origin"], "saved_scouting_ledger")
        self.assertEqual(proof["source"], source)

    def test_future_unsourced_and_conflicting_rows_cannot_set_hand(self):
        as_of = datetime(2026, 12, 12, 19, 29, 48, tzinfo=timezone.utc)
        left = dict(hand="L", source="https://api.nhle.com/", published_at="2026-12-12T08:00:00Z")
        right = dict(left, hand="R")
        future = dict(left, published_at="2026-12-13T00:00:00Z")
        for rows in ([future, dict(left, source=None)], [left, right]):
            self.assertEqual(saved_player_hand({}, None, {"hands":rows}, {}, as_of), ("", {}))

    def test_same_hand_preserves_permanent_source_priority(self):
        as_of = datetime(2026, 12, 12, 19, 29, 48, tzinfo=timezone.utc)
        proof = dict(hand="R", source="https://api.nhle.com/", published_at="2026-12-12T08:00:00Z")
        hand, row = saved_player_hand({"handedness_evidence":[proof]}, None, {"hands":[proof]}, {}, as_of)
        self.assertEqual((hand, row["origin"]), ("R", "permanent_player_ledger"))

class CreditedCreationTests(unittest.TestCase):
    def setUp(self):
        self.goal = dict(gameId="2026020215", eventId="470", shooterId=8482113,
                         assist1PlayerId=8477495, finishingAction="wrist",
                         goalieTarget="glove_side")
        self.route = dict(candidate_role="finisher", setup_player_ids=[],
                          play=dict(action="wrist", goalie_target="blocker_side",
                                    historical_goal_reference={"scorerId":"8482113"}))

    def test_historical_creator_does_not_need_current_unit_assignment(self):
        self.assertTrue(credited_creation_goal(self.route, "8482113", self.goal))
        self.assertEqual(self.route["setup_player_ids"], [])

    def test_neither_missing_assist_nor_wrong_scorer_proves_creation(self):
        self.assertFalse(credited_creation_goal(self.route, "8482113", dict(self.goal, assist1PlayerId=None)))
        self.assertFalse(credited_creation_goal(self.route, "8482113", dict(self.goal, shooterId=10)))
        self.assertFalse(credited_creation_goal(self.route, "8482113", dict(self.goal, finishingAction="snap")))

    def test_setup_route_still_requires_assist_and_current_setup_assignment(self):
        self.route["candidate_role"] = "setup"
        self.assertFalse(credited_creation_goal(self.route, "8477495", self.goal))
        self.route["setup_player_ids"] = ["8477495"]
        self.assertTrue(credited_creation_goal(self.route, "8477495", self.goal))
