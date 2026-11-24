"""All G4/G5 direct finish routes survive G10.5; no historical counts rank future scorers."""
import unittest
from nhl_true_blender_engine.direct_goal_routes import verified_direct_routes
from nhl_true_blender_engine.engine import challenger_proof

DAY="2026-11-19"
URL="https://api-web.nhle.com/v1/gamecenter/2026020100/play-by-play"
WEAK={"LOW_SLOT":{"goalsAgainst":6,"shotsAgainst":25}}
GOALIE={"sourceUrl":URL,"observedAt":"2026-11-18T12:00:00Z",
  "data":{"observedAreas":{"LOW_SLOT":{"officialConcededGoalEvents":[
   {"gameId":"2026020100","eventId":"40","sourceUrl":URL,
    "shotType":"wrist","shotOrigin":"LOW_SLOT"}]}}}}
DEFENSE={"sourceUrl":URL,"observedAt":"2026-11-18T12:00:00Z",
 "data":{"zoneConcessions":{"LOW_SLOT":{"independentGoalConcessionReview":True}}}}

def player(pid, past_goals, shot_type):
    release_url="https://api-web.nhle.com/v1/edge/skater-shot-location-detail/"+pid+"/now"
    return {"id":pid,"name":"Source fixture "+pid,
     "release":{"sourceUrl":release_url,"observedAt":"2026-11-18T12:00:00Z",
         "data":{"archetype":"OBSERVED_OWN_SHOT_ORIGIN","zone":"LOW_SLOT",
                 "attempts":20,"ownedGoals":past_goals,
                 "allRoutes":[{"zone":"LOW_SLOT","sog":20,
                               "ownedGoals":past_goals,"sourceUrl":release_url}]}},
     "shotMechanism":{"sourceUrl":URL,"observedAt":"2026-11-18T12:00:00Z",
         "data":{"sourceType":"OFFICIAL_NHL_DATED_PBP_SHOT_MECHANISM",
                 "playerId":pid,"slateDate":DAY,
                 "events":[{"sourceType":"OFFICIAL_NHL_DATED_PBP_SHOT_MECHANISM",
                           "shooterId":pid,"playerId":pid,
                           "gameId":"2026020100","eventId":pid,
                           "date":"2026-10-10","sourceUrl":URL,"type":"goal",
                           "shotType":shot_type,"x":80,"y":5}]}}}

class AllRouteSourceTests(unittest.TestCase):
 def test_actual_action_match_not_future_certainty(self):
    result=verified_direct_routes(player("8471101",2,"wrist"),WEAK,GOALIE,DEFENSE,DAY)
    self.assertEqual(result["physicalGoalActionRouteCount"],1)
    self.assertTrue(result["historicalEventsCannotCertifyTonightScorer"])
    self.assertTrue(result["G0GoalieWeakOwnGoalRoutes"][0]["goalActionMatched"])

 def test_historical_goal_count_does_not_beat_physical_match(self):
    finisher=player("8471101",1,"wrist")
    historical_leader=player("8471102",10,"snap")
    forward,rows=challenger_proof(finisher,[historical_leader],WEAK,
        opponent_coverage=DEFENSE["data"],goalie_history=GOALIE,slate_date=DAY)
    self.assertTrue(forward)
    self.assertEqual(rows[0]["status"],"DEFEATED")
    reverse,rows=challenger_proof(historical_leader,[finisher],WEAK,
        opponent_coverage=DEFENSE["data"],goalie_history=GOALIE,slate_date=DAY)
    self.assertFalse(reverse)
    self.assertEqual(rows[0]["status"],"RIVAL_DOMINATES")

 def test_both_verified_goals_remain_unresolved_instead_of_count_tiebreak(self):
    a=player("8471101",1,"wrist")
    b=player("8471102",10,"wrist")
    for first,second in ((a,b),(b,a)):
      ok,rows=challenger_proof(first,[second],WEAK,
          opponent_coverage=DEFENSE["data"],goalie_history=GOALIE,slate_date=DAY)
      self.assertFalse(ok)
      self.assertEqual(rows[0]["status"],"NO_DECISIVE_ROUTE_SEPARATION")

 def test_no_goalie_conceded_action_never_fabricated(self):
    output=verified_direct_routes(player("8471101",15,"wrist"),WEAK,
        {"data":{"observedAreas":{}}},DEFENSE,DAY)
    self.assertEqual(output["physicalGoalActionRouteCount"],0)
    self.assertTrue(output["noPhysicalActionMatchNotProofScorerCannotScore"])

 def test_recovered_multiple_finish_routes_not_ranked(self):
    p=player("8471101",2,"wrist")
    p["release"]["data"]["allRoutes"].append({"zone":"HIGH_SLOT","ownedGoals":1,"sog":2})
    p["shotMechanism"]["data"]["events"].append({
        **p["shotMechanism"]["data"]["events"][0],"eventId":"another",
        "x":70,"y":0})
    peer={"data":{"observedAreas":{
        "LOW_SLOT":GOALIE["data"]["observedAreas"]["LOW_SLOT"],
        "HIGH_SLOT":{"officialConcededGoalEvents":[{
            "gameId":"2026020100","eventId":"41","sourceUrl":URL,
            "shotType":"wrist","shotOrigin":"HIGH_SLOT"}]}}}}
    out=verified_direct_routes(p,{**WEAK,"HIGH_SLOT":{}},peer,DEFENSE,DAY)
    self.assertEqual(out["physicalGoalActionRouteCount"],2)
    self.assertTrue(out["multipleRoutesNotResolvedByHistoricalCounts"])
    self.assertIsNone(out["singleRouteOnlyWhenExactlyOneSourceMatched"])

if __name__=="__main__":unittest.main()
