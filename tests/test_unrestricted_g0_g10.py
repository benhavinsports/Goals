"""Guard the sole production selector against the retired G9 path."""
from pathlib import Path
from datetime import datetime, timezone
import unittest
from copy import deepcopy
from unrestricted.run_g0_g10 import complete_scoring_play, scorer_goal_zone_alignment, resolve_collectively, saved_player_hand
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

class CompletePlayPromotionTests(unittest.TestCase):
    def test_promotion_requires_linked_current_season_creation_and_defense(self):
        player = {"player_id": "finisher"}
        play = route(1)
        for event in play["scorer_goals"] + play["goalie_goals"]:
            event["date"] = "2026-11-01"
        play["defense_goals"] = [dict(gameId="defense", eventId="30", date="2026-10-31",
                                      shot_origin_xy=(72, 8))]
        play["finishing_player_ids"] = ["finisher"]
        play["creation_evidence"] = {"status": "SUPPORTED", "goal_event_ids": [["own-1", "10"]]}
        self.assertTrue(complete_scoring_play(player, play, "2026-09-01")["complete"])
        for field, replacement in (
            ("creation_evidence", {"status": "SUPPORTED", "goal_event_ids": [["different", "10"]]}),
            ("defense_goals", [dict(play["defense_goals"][0], shot_origin_xy=(35, 8))]),
            ("goalie_goals", [dict(play["goalie_goals"][0], date="2026-01-01")]),
            ("finishing_player_ids", ["setup-only"]),
        ):
            with self.subTest(field=field):
                partial = deepcopy(play)
                partial[field] = replacement
                result = complete_scoring_play(player, partial, "2026-09-01")
                self.assertFalse(result["complete"])
