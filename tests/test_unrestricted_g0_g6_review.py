"""Synthetic event-identity regression tests, plus frozen NHL EDGE measurements."""
import unittest
from copy import deepcopy

from unrestricted import alignment_g0_g6 as ag
from unrestricted.run_g0_g10 import run
from unrestricted.nhl_official_inputs import normalize_goals

DAY = "2026-12-09"
OBS = DAY + "T20:15:00Z"
ASOF = DAY + "T21:00:00Z"
START = "2026-12-10T00:00:00Z"
SRC = "https://example.invalid/test-fixture"
PBP = "https://example.invalid/credited-goal"


def stats(saves, shots, percentile):
    return dict(saves=saves, shots=shots, goals=shots-saves,
                save_pct=saves/shots, league_percentile=percentile)


def zone_profile(zones):
    return dict(zones=zones, source=SRC, published_at=OBS)


def goal(eid, scorer, pos, hand, action, *, goalie="101", zone="high_slot",
         against="DET", goal_target="glove_side", **kwargs):
    return dict(gameId="historical-1", eventId=str(eid), shooterId=str(scorer),
                type="goal", date="2026-12-05", credited=True, goalieId=goalie,
                emptyNet=False, shooterPosition=pos,
                shooterHandedness=hand, shooterHandednessSource=SRC, shooterHandednessPublishedAt=OBS,
                finishingAction=action, shotOriginZone=zone,
                goalieTarget=goal_target, againstTeamId=against,
                published_at=OBS, source=PBP, **kwargs)


def roster_row(pid, pos, hand, team="NJD", goalie="101"):
    return dict(game_id="2026020496", team=team, player_id=str(pid), player=f"Test player {pid}",
                position=pos, goalie=goalie, mode="projected", shoots=hand,
                source=SRC, published_at=OBS)


def inputs():
    gate0 = {"101": zone_profile({"high_slot":stats(32,42,.1091),"crease":stats(13,15,.9818),
                                 "r_point":stats(22,22,1),"behind_the_net":stats(3,4,.0577)}),
             "102": zone_profile({"high_slot":stats(20,24,.40),"crease":stats(8,13,.3091),
                                 "r_point":stats(18,19,.1091),"behind_the_net":stats(8,8,1)})}
    game = dict(game_id="2026020496", home_team="NJD", away_team="DET", date=DAY,
                home_goalie="102", away_goalie="101", start_utc=START, mode="projected",
                source=SRC, published_at=OBS, home_skater_ids=["1","2","3","4"], away_skater_ids=["9"])
    goals = [
        goal(11,1,"D","L","wrist", goalie="200",against="VAN", strength="PP",
             shooterArchetype="mobile_defenseman"),
        goal(12,2,"C","L","one_timer", goalie="200",against="VAN", strength="EV",
             shooterArchetype="interior_receiver"),
        goal(13,3,"R","R","wrist", goalie="200",against="VAN", zone="left_circle",
             shooterArchetype="circle_release_forward"),
        goal(14,4,"D","R","one_timer", goalie="200",against="VAN", strength="PP",
             shooterArchetype="return_feed_defenseman"),
        goal(21,21,"D","L","wrist",strength="EV"),
        goal(22,22,"D","L","wrist",strength="PP"),
        goal(23,23,"C","L","one_timer",strength="EV"),
        goal(24,24,"C","L","one_timer",goalie="201",strength="EV"),
        goal(25,25,"C","L","one_timer",goalie="201",strength="PP",zoneBoundary=True),
        goal(26,26,"D","R","one_timer",strength="EV",conditionalGoalieState="collision"),
        goal(27,27,"D","R","one_timer",goalie="201",strength="PP"),
        goal(28,28,"D","L","one_timer",strength="PP",zone="left_circle"),
        goal(29,29,"C","L","wrist",strength="EV",zone="left_circle"),
    ]
    ledger=dict(
        as_of=ASOF, mode="projected", whole_slate=False, g0_g6_alignment=ag.VERSION,
        stop_after_g6=True, slate=dict(date=DAY, game_ids=[game["game_id"]],source=SRC,published_at=OBS),
        games=[game], historicalOfficialPbpEvents=goals, edge_goalie_zones=gate0,
        historical_coverage={"DET":["historical-1","shutout-2"]},
        opportunities=[], deployments=[],
    )
    for pid, eid, unit, unit_kind, action in (
            ("1","11","PP:1","PP","wrist"),("2","12","EV:2","EV","one_timer"),
            ("4","14","PP:2","PP","one_timer")):
        common = dict(game_id=game["game_id"], team="NJD", unit=unit, mode="projected", date=DAY,
                      published_at=OBS, source=SRC)
        ledger["opportunities"].append(dict(**common,start_utc=START,unit_kind=unit_kind,
                    finishing_role="finisher",action=action,goalie_target="glove_side",
                    shot_origin_zone="high_slot",historical_goal_reference={
                        "gameId":"historical-1","eventId":eid,"scorerId":pid}))
        ledger["deployments"].append(dict(**common,player_id=pid,role="finisher"))
    roster=[roster_row(1,"D","L"),roster_row(2,"C","L"),roster_row(3,"R","R"),
            roster_row(4,"D","R"),roster_row(9,"C","L","DET","102")]
    return ledger,roster


class ReviewedGates(unittest.TestCase):
    def records(self, output, gate):
        return output["gate_trace"][gate]["records"]

    def test_nj_edge_receipt_locks_one_side_not_goal_totals(self):
        ledger, roster=inputs()
        # Lots of goals without verified zone annotations cannot flip G0.
        ledger["historicalOfficialPbpEvents"] += [
            goal(100+i,900,"C","L","wrist",goalie="102",against="NJD",zone=None)
            for i in range(30)
        ]
        out=run(ledger,roster,DAY)
        g0=self.records(out,"G0")[0]
        self.assertEqual((g0["attacking_sides"],g0["selected_shot_origin_zone"]),(["home"],"high_slot"))
        self.assertEqual(self.records(out,"G1")[0]["eligible_player_ids"],["1","2","3","4"])
        self.assertEqual(list(out["gate_trace"]),["G0","G1","G2","G3","G4","G5","G6"])
        self.assertFalse(out["certified"])
        self.assertEqual(out["core"],[])

    def test_no_edge_no_raw_goal_fallback(self):
        ledger,roster=inputs()
        ledger["edge_goalie_zones"].pop("102")
        out=run(ledger,roster,DAY)
        self.assertEqual(self.records(out,"G0")[0]["attacking_sides"],[])
        self.assertEqual(self.records(out,"G1"),[])

    def test_archetype_and_handed_position_are_not_generic_shot_type(self):
        ledger,roster=inputs()
        ledger["historicalOfficialPbpEvents"].append(
            goal(15,3,"R","R",None,goalie="200", against="VAN",officialShotType="wrist"))
        result=run(ledger,roster,DAY)
        arch={r["player_id"]:r for r in self.records(result,"G2")}
        self.assertEqual(arch["3"]["decision"],"ELIMINATED")
        hand={r["player_id"]:r for r in self.records(result,"G3")}
        self.assertEqual(hand["1"]["target_goalie_credited_goals_by_hand_and_position"],
                         {"left_F":1,"right_F":0,"left_D":2,"right_D":1})
        self.assertEqual(hand["2"]["matching_concession_event_ids"],[["historical-1","23"]])
        self.assertEqual(hand["2"]["decision"],"PASS") # non-leading profile

    def test_conditional_goalie_support_stays_flagged_and_is_counted_only_at_defense(self):
        ledger,roster=inputs()
        result=run(ledger,roster,DAY)
        matching={r["player_id"]:r for r in self.records(result,"G4")}
        self.assertEqual(matching["4"]["decision"],"CARRY_FLAGGED")
        self.assertEqual(matching["1"]["aligned_mechanisms"][0]["target"],"glove_side")
        defense={r["player_id"]:r for r in self.records(result,"G6")}
        self.assertEqual(defense["4"]["decision"],"CARRY_FLAGGED")
        for pid, expected in (("1",{"EV":1,"PP":1}),("2",{"EV":2}),("4",{"EV":1,"PP":1})):
            counts=defense[pid]["defensive_support"][0]["credited_concession_counts"]
            self.assertEqual(counts["direct_by_strength"],expected)
        self.assertEqual(defense["2"]["defensive_support"][0]["credited_concession_counts"]["edge_by_strength"],
                         {"PP":1})
        self.assertEqual(defense["2"]["defense_sample_game_count"],2)

    def test_no_inferred_net_entry_or_cross_strength_deployment(self):
        ledger,roster=inputs()
        ledger["historicalOfficialPbpEvents"][0]["goalieTarget"]=None
        ledger["opportunities"][1]["unit_kind"]="PP"
        result=run(ledger,roster,DAY)
        match={r["player_id"]:r for r in self.records(result,"G4")}
        self.assertEqual(match["1"]["decision"],"CARRY_FLAGGED")
        access={r["player_id"]:r for r in self.records(result,"G5")}
        self.assertFalse(access["2"]["advanced"])

    def test_preserves_official_shooter_position_and_strength(self):
        pbp={"id":1,"gameDate":DAY,"gameState":"OFF",
             "homeTeam":{"id":2,"abbrev":"NJD","score":0},"awayTeam":{"id":3,"abbrev":"DET","score":1},
             "rosterSpots":[{"playerId":9,"positionCode":"D","lastName":{"default":"Test"}}],
             "plays":[{"typeDescKey":"goal","eventId":55,"periodDescriptor":{"periodType":"REG"},
                       "situationCode":"1541","details":{"scoringPlayerId":9,"eventOwnerTeamId":3,
                                                         "goalieInNetId":7,"xCoord":61,"yCoord":5}}]}
        e=normalize_goals(pbp,1,DAY,OBS,SRC)[0]
        self.assertEqual((e["shooterPosition"],e["strength"]),("D","PP"))
        self.assertNotIn("goalieTarget",e)


if __name__=="__main__":
    unittest.main()
