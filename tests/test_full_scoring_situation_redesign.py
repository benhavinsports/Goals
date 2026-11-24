"""Research contract: one scoring situation across existing G4–G17 gates.

Real historical goal-event actor identity, as-of cutoff and opponent-goalie
weakness are required. These fixtures do not claim a 3/3 game prediction.
"""
import inspect
import unittest
from nhl_true_blender_engine.scorer_situation_chain import (
    scorer_situations, compare_scorer_situations,
    separate_direct_recipients, scenario_gate_owners)
from nhl_true_blender_engine import engine

DATE="2026-11-19"
GAME="2026020355"
GOALIE="8477465"
URL=lambda gid: f"https://api-web.nhle.com/v1/gamecenter/{gid}/play-by-play"
OPP="2026020199"
GA="2026020188"
def person(pid,assistant=None,strength="1551",zone="LOW_SLOT",typ="wrist"):
    e={"type":"goal","sourceType":"OFFICIAL_NHL_DATED_PBP_SHOT_MECHANISM",
       "playerId":pid,"shooterId":pid,"scorerPlayerId":pid,
       "assist1PlayerId":assistant,"gameId":OPP,"eventId":pid,
       "date":"2026-11-01","shotType":typ,"originZones":[zone],
       "situationCode":strength,"sourceUrl":URL(OPP)}
    return {"id":pid,"shotMechanism":{"sourceUrl":URL(OPP),
      "data":{"playerId":pid,"slateDate":DATE,"events":[e]}},
      "handedness":{"data":{"shoots":"L"}}}
GOALIE_SOURCE={"sourceUrl":URL(GA),"data":{"goalieId":GOALIE,
 "observedAreas":{"LOW_SLOT":{"officialConcededGoalEvents":[{
 "gameId":GA,"eventId":"77","date":"2026-10-31","sourceUrl":URL(GA),
 "goalieId":GOALIE,"shotType":"wrist","shooterHand":"L"}]},
 "HIGH_SLOT":{"officialConcededGoalEvents":[{
 "gameId":GA,"eventId":"78","date":"2026-10-31","sourceUrl":URL(GA),
 "goalieId":GOALIE,"shotType":"wrist","shooterHand":"L"}]}}}}
DEFENSE={"data":{"zoneConcessions":{
 "LOW_SLOT":{"independentGoalConcessionReview":True},
 "HIGH_SLOT":{"independentGoalConcessionReview":False}}}}
WEAK={"LOW_SLOT":{},"HIGH_SLOT":{}}
def routes(p):
    return scorer_situations(p,GOALIE_SOURCE,GOALIE,GAME,WEAK,DATE,DEFENSE)


class OriginalGateSituationRedesign(unittest.TestCase):
    def test_goal_actor_never_assist(self):
        a=routes(person("8471101","8471102"))
        self.assertEqual(len(a),1)
        self.assertEqual(a[0]["officialScorerId"],"8471101")
        self.assertEqual(a[0]["officialAssistIds"],["8471102"])
        self.assertTrue(a[0]["notEvidenceOfTonightGoal"])

    def test_same_physical_situation_never_ranks_by_historical_count(self):
        a=routes(person("8471101","8471102"))
        b=routes(person("8471102","8471101"))
        one=compare_scorer_situations(a,b)
        two=compare_scorer_situations(b,a)
        self.assertEqual(one["decision"],"COMPETING_FINISHERS_UNSEPARATED")
        self.assertEqual(two["decision"],"COMPETING_FINISHERS_UNSEPARATED")
        self.assertFalse(one["historicalGoalCountTiebreakUsed"])
        self.assertFalse(two["historicalGoalCountTiebreakUsed"])

    def test_historical_direct_scorer_not_prospective_goal_certainty(self):
        a=routes(person("8471101","8471102"))
        b=routes(person("8471102"))
        cmp=compare_scorer_situations(a,b)
        self.assertIn("CANDIDATE_SCORER",cmp["decision"])
        self.assertFalse(cmp["futureScorerProven"])

    def test_strength_state_not_collapsed(self):
        a=routes(person("8471101",strength="1551"))
        b=routes(person("8471102",strength="1441"))
        self.assertEqual(compare_scorer_situations(a,b)["decision"],
                         "DIFFERENT_PHYSICAL_SCORING_SITUATIONS")

    def test_missing_strength_cannot_claim_no_competition(self):
        a=routes(person("8471101",strength=None))
        b=routes(person("8471102",strength="1441"))
        cmp=compare_scorer_situations(a,b)
        self.assertEqual(cmp["decision"],"COMPETING_FINISHERS_UNSEPARATED")
        self.assertEqual(cmp["unknownStrengthPotentialOverlap"],1)

    def test_no_post_cutoff_goal_or_assist_promotion(self):
        a=person("8471101","8471102")
        a["shotMechanism"]["data"]["events"][0]["date"]=DATE
        self.assertEqual(routes(a),[])
        b=person("8471102","8471101")
        b["shotMechanism"]["data"]["events"][0]["scorerPlayerId"]="8471101"
        self.assertEqual(routes(b),[])

    def test_goalie_handedness_no_invented_target(self):
        p=person("8471101")
        p["handedness"]["data"]["shoots"]="R"
        self.assertEqual(routes(p),[])

    def test_multiple_goaling_lanes_not_collapsed(self):
        p=person("8471101","8471102")
        goal=p["shotMechanism"]["data"]["events"][0].copy()
        goal["eventId"]="second"
        goal["originZones"]=["HIGH_SLOT"]
        p["shotMechanism"]["data"]["events"].append(goal)
        a=routes(p)
        self.assertEqual(len(a),2)
        graph=scenario_gate_owners(a)
        self.assertEqual(len(graph["G4"]["ownFinishingRoutes"]),2)
        self.assertFalse(graph["G9"]["independentTeamDefenseReviewed"])

    def test_complete_meaningful_teammate_compare_without_double_victories(self):
        a=person("8471101","8471102")
        b=person("8471102","8471101")
        pool={a["id"]:routes(a),b["id"]:routes(b)}
        left,rows=separate_direct_recipients(a,[b],pool)
        right,other=separate_direct_recipients(b,[a],pool)
        self.assertFalse(left)
        self.assertFalse(right)
        self.assertEqual(rows[0]["status"],"NO_DECISIVE_ROUTE_SEPARATION")
        self.assertEqual(other[0]["status"],"NO_DECISIVE_ROUTE_SEPARATION")
        self.assertEqual(len(rows),1)
        self.assertEqual(len(other),1)

    def test_original_master_overlay_order_and_only_one_g18(self):
        self.assertEqual(engine.EXECUTION_ORDER,["G0"]+
                         [f"G{i}" for i in range(1,11)]+["G10.5"]+
                         [f"G{i}" for i in range(11,19)])
        self.assertEqual(engine.EXECUTION_ORDER.count("G18"),1)
        self.assertEqual(len(engine.OVERLAY),16)
        source=inspect.getsource(engine.evaluate_skater)
        self.assertIn("separate_direct_recipients(player,rivals,all_scenarios)",source)
        self.assertIn("situation_owners['G5']",source)
        self.assertIn("situation_owners['G15']",source)
        self.assertNotIn("wins,rows=challenger_proof(player,rivals",source)

if __name__=="__main__":
    unittest.main()
