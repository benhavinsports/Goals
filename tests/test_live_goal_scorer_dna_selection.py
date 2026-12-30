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

class OfficialGateZeroDNATest(unittest.TestCase):
    def test_same_event_route_is_used_at_gate_zero_and_reused_for_eligible_skaters(self):
        from datetime import datetime, timezone
        from unrestricted.ledger_dna_context import LedgerDNAContext

        def goal(gid, event, pid, goalie, lane, action="snap", target="glove_side", **extra):
            return {"gameId": gid, "eventId": event, "shooterId": pid, "goalieId": goalie,
                    "date": "2026-10-10", "published_at": "2026-10-11T00:00:00Z",
                    "source": "https://www.nhl.com/evidence", "edgeAreaSource": "https://www.nhl.com/evidence",
                    "edgeArea": lane, "finishingAction": action, "goalieTarget": target, **extra}

        cutoff = datetime(2026, 12, 1, tzinfo=timezone.utc)
        base = [goal("past1", "1", "s1", "g1", "high_slot"),
                goal("past2", "2", "s2", "g2", "high_slot"),
                goal("past7", "7", "s7", "g1", "high_slot", action="wrist", target="blocker_side"),
                goal("past3", "3", "s3", "g1", "behind_the_net", target=""),
                goal("past4", "4", "s4", "g1", "behind_the_net", action="",
                     target="blocker_side"),
                goal("today", "5", "s1", "g1", "behind_the_net"),
                goal("past5", "6", "s1", "g1", "high_slot",
                     ledgerRejectedLegacyFields={"edgeArea": True})]
        context = LedgerDNAContext({"verified_goal_event_ledger": base}, {"today"}, cutoff, "2026-12-01")
        areas = {"high_slot": {"goalsAgainst": 5, "savePctg": .85, "leaguePercentile": .4},
                 "behind_the_net": {"goalsAgainst": 2, "savePctg": .5, "leaguePercentile": .01}}
        game = {"game_id": "today", "home_goalie": "g1", "away_goalie": "g2"}
        comparison = {"g1": {"areas": areas}, "g2": {"areas": {
            "high_slot": {"goalsAgainst": 3, "savePctg": .90, "leaguePercentile": .6},
            "behind_the_net": {"goalsAgainst": 0, "savePctg": 1, "leaguePercentile": .9}}}}
        winner, diagnostics, used = context.g0(game, comparison)
        self.assertTrue(used)
        self.assertEqual((winner["goalie"], winner["lane"]), ("g1", "high_slot"))
        self.assertEqual([r["ledger_dna_concessions"] for r in diagnostics if r["lane"] == "behind_the_net"], [[]])
        support = context.support("s1", "g1", winner["lane"])
        self.assertEqual(support["skater_events"][0]["event"], ["past1", "1", "s1", "g1"])
        self.assertIn(support["skater_events"][0], support["goalie_events"])
        self.assertEqual(len(support["goalie_events"]), 2)
        self.assertFalse(context.own_lane_goals("s1", "behind_the_net", ["snap"]))
        self.assertEqual(len(context.own_lane_goals("s1", "high_slot", ["snap"])), 1)
        self.assertFalse(context.own_lane_goals("s1", "high_slot", ["wrist"]))


if __name__=="__main__":
    unittest.main()

class CurrentSeasonContinuationTest(unittest.TestCase):
    def test_exact_route_tie_continues_to_independent_partial_action_lanes(self):
        from datetime import datetime, timezone
        from unrestricted.ledger_dna_context import LedgerDNAContext
        def row(game,goalie,action,lane,target,date="2026-10-10"):
            return dict(gameId=game,eventId="1",shooterId="s"+game,goalieId=goalie,date=date,
                        published_at=date+"T20:00:00Z",source="https://www.nhl.com/evidence",
                        edgeAreaSource="https://www.nhl.com/evidence",edgeArea=lane,
                        finishingAction=action,goalieTarget=target)
        goals=[row("1","g1","wrist","l_circle","glove_side"),
               row("2","g2","wrist","r_circle","glove_side"),
               row("3","g1","snap","l_circle",""),
               row("4","g2","slap","r_circle","blocker_side","2026-03-01")]
        context=LedgerDNAContext({"verified_goal_event_ledger":goals},{"today"},datetime(2026,12,1,tzinfo=timezone.utc),"2026-12-01")
        winner,rows,used=context.g0({"game_id":"today","home_goalie":"g1","away_goalie":"g2"}, {})
        self.assertTrue(used)
        self.assertEqual((winner["goalie"],winner["lane"]),("g1","l_circle"))
        self.assertEqual(winner["credited_route_count"],1)
        self.assertEqual(winner["partial_action_lane_paths"],2)
        self.assertEqual(len(winner["ledger_dna_concessions"]),1)
