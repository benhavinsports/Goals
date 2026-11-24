"""Original G0 / G5 / G10.5 source-only integration: no new scoring weights."""
import unittest
from nhl_true_blender_engine.engine import g0_source_matched_finishing_path
from nhl_true_blender_engine.goal_event_chain import (
    same_lane_goalie_conceded_goal_mechanism)

DATE="2026-11-23"
G="2026020301"
URL=f"https://api-web.nhle.com/v1/gamecenter/{G}/play-by-play"


def skater(pid, zone="Low Slot", goals=1, shot="wrist", *,
           credited=True, have_event=True):
    row={"id":str(pid),"position":"C","availability":"PROJECTED_ACTIVE",
         "release":{"observedAt":"2026-11-23T13:00:00Z",
                    "sourceUrl":"https://api-web.nhle.com/v1/edge/skater-shot-location-detail/123/now",
                    "data":{"allRoutes":[{"zone":zone,"sog":3,
                                          "ownedGoals":goals}]}}}
    if have_event:
        row["shotMechanism"]={"observedAt":"2026-11-23T13:00:00Z",
            "sourceUrl":URL,
            "data":{"playerId":str(pid),"slateDate":DATE,
                "events":[{
                    "type":"goal","gameId":G,"eventId":str(pid),
                    "date":"2026-11-20","playerId":str(pid),
                    "scorerPlayerId":str(pid) if credited else "901",
                    "assist1PlayerId":"901" if credited else str(pid),
                    "shotType":shot,"originZones":["LOW_SLOT"],
                    "sourceUrl":URL,
                    "sourceType":"OFFICIAL_NHL_DATED_PBP_SHOT_MECHANISM"}]}}
    return row


def goalie_context(shot="wrist"):
    return {"observedAreas":{"Low Slot":{
        "officialConcededGoalEvents":[{
            "gameId":G,"eventId":"51","date":"2026-11-20",
            "actualCreditedGoalConceded":True,
            "goalieId":"999","shotOrigin":"Low Slot",
            "shotType":shot,"sourceUrl":URL}]}}}


class OriginalGateMechanismBridge(unittest.TestCase):
    def test_g0_both_goalies_first_then_source_own_goal_route(self):
        players=[skater("100",zone="Low Slot",goals=2),
                 skater("200",zone="R Point",goals=0)]
        game={"rosters":{"ABC":{"observedAt":"2026-11-23T13:00:00Z",
          "sourceUrl":"https://api-web.nhle.com/v1/roster/ABC/current",
          "data":{"players":players}}}}
        def direction(weak):
            return {"goalieProfileEvidenced":True,"attacker":"ABC",
                    "targetGoalies":[{"goalieId":"999",
                                      "weakZones":weak}]}
        no=g0_source_matched_finishing_path(game,direction({"R_POINT":{}}))
        yes=g0_source_matched_finishing_path(game,direction({"LOW_SLOT":{}}))
        self.assertFalse(no["positiveOwnGoalRoute"])
        self.assertTrue(yes["positiveOwnGoalRoute"])
        self.assertEqual(yes["scorerPathCandidatesWithoutPreselection"],1)
        self.assertEqual(no["releasedMechanismSourceRows"],2)
    def test_goal_action_separates_scorer_not_assister(self):
        candidate=skater("100",shot="wrist")
        rival=skater("200",shot="snap")
        result=same_lane_goalie_conceded_goal_mechanism(
            candidate,rival,"LOW_SLOT",DATE,"999",goalie_context("wrist"))
        self.assertEqual(result["result"],"CANDIDATE")
        self.assertTrue(result["bothRolesOfficiallyCredited"])
        self.assertTrue(result["noGoalTotalsTiebreak"])
        result=same_lane_goalie_conceded_goal_mechanism(
            candidate,rival,"LOW_SLOT",DATE,"999",goalie_context("snap"))
        self.assertEqual(result["result"],"RIVAL")
    def test_shared_route_and_missing_proof_not_forced(self):
        cand=skater("100")
        same=skater("200")
        self.assertIsNone(same_lane_goalie_conceded_goal_mechanism(
            cand,same,"LOW_SLOT",DATE,"999",goalie_context()))
        missing=skater("201",have_event=False)
        self.assertIsNone(same_lane_goalie_conceded_goal_mechanism(
            cand,missing,"LOW_SLOT",DATE,"999",goalie_context()))
        uncredited=skater("202",credited=False)
        self.assertIsNone(same_lane_goalie_conceded_goal_mechanism(
            cand,uncredited,"LOW_SLOT",DATE,"999",goalie_context()))
    def test_postcutoff_goalie_event_cannot_decide(self):
        context=goalie_context()
        context["observedAreas"]["Low Slot"]["officialConcededGoalEvents"][0]["date"]=DATE
        self.assertIsNone(same_lane_goalie_conceded_goal_mechanism(
            skater("100"),skater("200",shot="snap"),
            "LOW_SLOT",DATE,"999",context))


if __name__=="__main__":
    unittest.main()
