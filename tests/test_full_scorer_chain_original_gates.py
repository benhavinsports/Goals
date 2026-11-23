"""Source-backed scorer/assist chain and original G10.5 integration.

Research branch tests real original challenger comparison, not a new ranking
algorithm or an invented historical 3/3 result.
"""
import unittest
from nhl_true_blender_engine.historical_shots import extract_events
from nhl_true_blender_engine.goal_event_chain import (
    verified_goal_chain, source_recorded_goal_chains, same_lane_scorer_vs_feeder,
)
from nhl_true_blender_engine.engine import challenger_proof
from nhl_true_blender_engine.official_defense_coverage import conservative_zone

GAME = "2026020099"
URL = f"https://api-web.nhle.com/v1/gamecenter/{GAME}/play-by-play"
SLATE = "2026-11-19"
DAY = "2026-11-10"
SCORER = "8471101"
FEEDER = "8471102"
ZONE = conservative_zone(80,5)


def goal_event(scorer=SCORER, feeder=FEEDER, day=DAY, event_id="25",
               shot_type="wrist", origin=True):
    return {
        "sourceType": "OFFICIAL_NHL_DATED_PBP_SHOT_MECHANISM",
        "type": "goal", "gameId": GAME, "eventId": event_id, "date": day,
        "sourceUrl": URL, "shooterId": scorer, "scorerPlayerId": scorer,
        "assist1PlayerId": feeder, "assist2PlayerId": None,
        "shotType": shot_type, "goalieId": "8471110",
        "x": 80, "y": 5,
        "originZones": [ZONE] if origin else [],
    }


def player(pid, lane_goals, own_goal_events):
    return {
        "id": pid, "name": "Test Player",
        "shotMechanism": {
            "sourceUrl": URL, "observedAt": "2026-11-18T14:00:00+00:00",
            "data": {
                "sourceType": "MULTI_PROVIDER_DATED_SHOT_MECHANISM",
                "slateDate": SLATE, "playerId": pid, "events": own_goal_events,
            }
        },
        "release": {
            "sourceUrl": URL, "observedAt": "2026-11-18T14:00:00+00:00",
            "data": {
                "archetype": "wrist release", "zone": ZONE,
                "attempts": 15, "ownedGoals": lane_goals,
                "allRoutes": [{"zone": ZONE, "sog": 15,
                               "ownedGoals": lane_goals}],
            },
        },
        "deployment": {
            "sourceUrl": URL, "observedAt": "2026-11-18T14:00:00+00:00",
            "data": {"EV": "L2", "status": "PROJECTED"}
        },
    }


class FullScorerChainTests(unittest.TestCase):
    def test_nhl_extraction_preserves_credited_scorer_and_two_assists(self):
        raw = {"url": URL, "data": {"plays": [
            {"typeDescKey": "goal", "eventId": 25,
             "periodDescriptor": {"number": 1},
             "details": {"scoringPlayerId": int(SCORER),
                         "assist1PlayerId": int(FEEDER),
                         "assist2PlayerId": 8471113,
                         "shootingPlayerId": 8471114,
                         "goalieInNetId": 8471110,
                         "shotType": "wrist",
                         "xCoord": 80, "yCoord": 5}},
        ]}}
        events = extract_events(raw, GAME, DAY)
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["shooterId"], SCORER)
        self.assertEqual(events[0]["scorerPlayerId"], SCORER)
        self.assertEqual(events[0]["assist1PlayerId"], FEEDER)
        self.assertEqual(events[0]["assist2PlayerId"], "8471113")
        self.assertEqual(events[0]["goalieId"], "8471110")
        record = verified_goal_chain(events[0], SLATE)
        self.assertEqual(record["scorerPlayerId"], SCORER)
        self.assertEqual(record["creditedAssistPlayerIds"],
                         [FEEDER, "8471113"])
        self.assertNotIn(SCORER, record["creditedAssistPlayerIds"])

    def test_goal_without_explicit_credited_scorer_is_never_inferred(self):
        raw={"url": URL, "data": {"plays": [
            {"typeDescKey": "goal", "eventId": 28,
             "details": {"shootingPlayerId": int(FEEDER),
                         "assist1PlayerId": int(SCORER),
                         "shotType": "wrist"}},
        ]}}
        self.assertEqual(extract_events(raw,GAME,DAY),[])
        fake=goal_event()
        fake.pop("scorerPlayerId")
        self.assertIsNone(verified_goal_chain(fake,SLATE))

    def test_postcutoff_same_game_and_wrong_host_are_not_included(self):
        event=goal_event(day=SLATE)
        self.assertIsNone(verified_goal_chain(event,SLATE))
        event=goal_event()
        event["sourceUrl"]="https://moneypuck.com/a"
        self.assertIsNone(verified_goal_chain(event,SLATE))
        event=goal_event()
        event["sourceUrl"]=URL.replace(GAME,"2026020001")
        self.assertIsNone(verified_goal_chain(event,SLATE))

    def test_assists_are_not_self_owned_goals_and_missing_assist_is_unknown(self):
        e=goal_event()
        self.assertEqual(verified_goal_chain(e,SLATE)["scorerPlayerId"],SCORER)
        bad=goal_event(feeder=SCORER)
        self.assertIsNone(verified_goal_chain(bad,SLATE))
        e=goal_event(feeder=None)
        chain=verified_goal_chain(e,SLATE)
        self.assertEqual(chain["creditedAssistPlayerIds"], [])
        self.assertTrue(chain["missingAssistsDoNotEstablishNoSetup"])

    def test_direct_scorer_beats_assist_provider_despite_fewer_past_goals(self):
        scorer=player(SCORER,2,[goal_event()])
        feeder=player(FEEDER,8,[])
        proof=same_lane_scorer_vs_feeder(scorer,feeder,ZONE,SLATE)
        self.assertEqual(proof["result"],"CANDIDATE")
        self.assertEqual(proof["candidateOwnGoalEvents"],1)
        self.assertEqual(proof["rivalOwnGoalEvents"],0)
        # Invoke the real original G10.5 challenger logic as well.
        win,rows=challenger_proof(scorer,[feeder],{ZONE:{"goalsAgainst":6}},
             opponent_coverage={"zoneConcessions":{
                 ZONE:{"independentGoalConcessionReview":True}}})
        self.assertTrue(win)
        self.assertEqual(rows[0]["status"],"DEFEATED")
        self.assertEqual(rows[0]["decisionBasis"],
                         "EXACT_GOALIE_WEAK_AREA_CREDITED_GOAL_OWNERSHIP")
        self.assertEqual(rows[0]["tonightMatchupComparison"]["comparison"],
                         "OFFICIAL_SAME_GOAL_SCORER_VERSUS_CREDITED_ASSIST_ACTOR")

    def test_reversed_goal_credit_reverses_recipient(self):
        scorer=player(SCORER,4,[])
        rival=player(FEEDER,1,[goal_event(scorer=FEEDER,feeder=SCORER)])
        win,rows=challenger_proof(scorer,[rival],{ZONE:{"goalsAgainst":6}},
             opponent_coverage={"zoneConcessions":{
                 ZONE:{"independentGoalConcessionReview":True}}})
        self.assertFalse(win)
        self.assertEqual(rows[0]["status"],"RIVAL_DOMINATES")

    def test_both_directions_recorded_remain_unresolved(self):
        a=player(SCORER,2,[goal_event(scorer=SCORER,feeder=FEEDER)])
        b=player(FEEDER,3,[goal_event(scorer=FEEDER,feeder=SCORER,
                                      event_id="26")])
        proof=same_lane_scorer_vs_feeder(a,b,ZONE,SLATE)
        self.assertEqual(proof["result"],"UNSEPARATED")

    def test_historical_goal_totals_alone_never_justify_recipient(self):
        a=player(SCORER,2,[])
        b=player(FEEDER,10,[])
        self.assertIsNone(same_lane_scorer_vs_feeder(a,b,ZONE,SLATE))
        win,rows=challenger_proof(a,[b],{ZONE:{"goalsAgainst":6}},
             opponent_coverage={"zoneConcessions":{
                 ZONE:{"independentGoalConcessionReview":True}}})
        self.assertFalse(win)
        self.assertEqual(rows[0]["status"],"NO_DECISIVE_ROUTE_SEPARATION")

    def test_no_future_credited_goal_proves_a_pregame_recipient(self):
        e=goal_event(day=SLATE)
        a=player(SCORER,2,[e])
        b=player(FEEDER,10,[])
        self.assertEqual(source_recorded_goal_chains(a,SLATE),[])
        self.assertIsNone(same_lane_scorer_vs_feeder(a,b,ZONE,SLATE))


if __name__ == "__main__":
    unittest.main()
