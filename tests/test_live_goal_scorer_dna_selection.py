import unittest
from unittest.mock import patch

from unrestricted.run_g0_g10 import resolve_collectively
from unrestricted.goal_scorer_dna_selection import unique_choice


def pair(player):
    p = dict(game_id="g1", player_id=player, goalie="goalie")
    facts = dict(shooting_orientation=True, deployment=True, defense=True,
                 puck_creation=True, independent_recipient=False)
    r = dict(unit="PP:PP1", action="snap", target="glove_side", g0_lane="r_circle",
             creation="assist", origin="cross_ice", facts=facts,
             creation_evidence={"status": "SUPPORTED", "goal_event_ids": [["past", "1"]]},
             receiver_tendency=None, scorer_goals=[], goalie_goals=[])
    conclusion = dict(scorer_owned_goal_events=[["past","1"]], goalie_concession_events=[["older","2"]])
    return p, r, conclusion


def dna(lane="r_circle", strength="pp", verified=True):
    return dict(depth=6, target_goalie="goalie", goalie_target="verified_match" if verified else "unknown",
                axes=dict(release_zone=lane, strength=strength, action="snap", goalie_target="glove_side"))


class OfficialGoalScorerDNATest(unittest.TestCase):
    def test_native_gate9_can_resolve_a_tie_and_preserves_native_size_contract(self):
        a, b = pair("a"), pair("b")
        r = dict(matched_zone_receipts=[{"basis":"credited_event_zone","zone":"r_circle",
                    "scorer_events":[["past","1"]],"concession_events":[["older","2"]]}])
        def run(e):
            records = []
            with patch("unrestricted.run_g0_g10.scorer_goal_zone_alignment",return_value=r), \
                 patch("unrestricted.run_g0_g10.evidence_axes", return_value={}):
                selected=resolve_collectively([a[0],b[0]], [a,b], lambda _,**x:records.append(x),dna_evidence=e)
            return selected, {k:v for row in records for k,v in row.items() if k in ("dna_matchup_resolution","matchup_survivor")}
        self.assertEqual(run(None),([],{"matchup_survivor":None}))
        self.assertEqual(run({"g1":{"b":[dna()]}}),([],{"dna_matchup_resolution":["g1","b"],"matchup_survivor":["g1","b"]}))
        for proof in (dna(lane="l_circle"),dna(strength="ev"),dna(verified=False)):
            self.assertEqual(run({"g1":{"b":[proof]}}),([],{"matchup_survivor":None}))
        self.assertEqual(run({"g1":{"a":[dna()],"b":[dna()]}}),([],{"matchup_survivor":None}))

    def test_official_dna_cannot_restore_an_ineligible_player(self):
        a = ("g1","a")
        self.assertEqual(unique_choice({a},{a:[{**pair("a")[1],"goalie":"goalie"}]},
                                       {"g1":{"b":[dna()]}}),(None,[]))


if __name__=="__main__":
    unittest.main()
