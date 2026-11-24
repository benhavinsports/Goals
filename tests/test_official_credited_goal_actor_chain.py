"""Preserve officially credited NHL goal actor vs feeder throughout original evidence.

Synthetic fixtures test identities, not a claim of predicting a future goal.
"""
import unittest
from nhl_true_blender_engine.historical_shots import extract_events
from nhl_true_blender_engine.shooter_mechanism import (
    shooter_mechanism, mechanism_events, SOURCE_TYPE)


GAME = "2026020114"
URL = f"https://api-web.nhle.com/v1/gamecenter/{GAME}/play-by-play"
DATE = "2026-10-18"
SLATE = "2026-11-19"
FINISHER = "8471101"
FEEDER = "8471102"


class CreditedGoalActors(unittest.TestCase):
    def test_nhl_scorer_is_not_shooting_participant_or_assister(self):
        pbp = {"url": URL, "data": {"plays": [
            {"typeDescKey":"goal","eventId":101,
             "periodDescriptor":{"number":1},
             "details":{"scoringPlayerId":int(FINISHER),
                        "shootingPlayerId":8471199,
                        "assist1PlayerId":int(FEEDER),
                        "assist2PlayerId":8471103,
                        "goalieInNetId":8471104,
                        "shotType":"wrist","xCoord":75,"yCoord":8}},
            {"typeDescKey":"shot-on-goal","eventId":102,
             "details":{"shootingPlayerId":8471199,
                        "shotType":"snap","xCoord":74,"yCoord":6}}
        ]}}
        data=extract_events(pbp,GAME,DATE)
        self.assertEqual(len(data),2)
        goal,shot=data
        self.assertEqual(goal["shooterId"],FINISHER)
        self.assertEqual(goal["scorerPlayerId"],FINISHER)
        self.assertEqual(goal["assist1PlayerId"],FEEDER)
        self.assertEqual(goal["assist2PlayerId"],"8471103")
        self.assertIsNone(shot["scorerPlayerId"])
        self.assertEqual(shot["shooterId"],"8471199")

        player={"id":FINISHER,
            "release":{"sourceUrl":URL,"observedAt":"2026-11-18T15:00:00Z",
                       "data":{"zone":"LOW_SLOT"}},
            "shotMechanism":{
                "sourceUrl":URL,"observedAt":"2026-11-18T15:00:00Z",
                "data":{"slateDate":SLATE,"playerId":FINISHER,
                        "sourceType":SOURCE_TYPE,
                        "events":mechanism_events(data,FINISHER,SLATE)}}}
        record=shooter_mechanism(player,{"zone":"LOW_SLOT"},SLATE)
        self.assertEqual(len(record["historicalGoalActorChain"]),1)
        chain=record["historicalGoalActorChain"][0]
        self.assertEqual(chain["scorerPlayerId"],FINISHER)
        self.assertEqual(chain["assist1PlayerId"],FEEDER)
        self.assertEqual(chain["assist2PlayerId"],"8471103")
        self.assertTrue(chain["notEvidenceOfFutureGoalCredit"])

    def test_missing_nhl_goal_scorer_never_backfills_from_shooter(self):
        raw={"url":URL,"data":{"plays":[
            {"typeDescKey":"goal","eventId":103,
             "details":{"shootingPlayerId":int(FINISHER),
                        "assist1PlayerId":int(FEEDER),
                        "shotType":"wrist"}},
        ]}}
        self.assertEqual(extract_events(raw,GAME,DATE),[])

    def test_no_postcutoff_goal_chain(self):
        e={"gameId":GAME,"date":SLATE,"eventId":"88",
            "sourceType":SOURCE_TYPE,
            "shooterId":FINISHER,"scorerPlayerId":FINISHER,
            "assist1PlayerId":FEEDER,"type":"goal","shotType":"wrist",
            "x":75,"y":8,"sourceUrl":URL}
        player={"id":FINISHER,"shotMechanism":{
            "sourceUrl":URL,"observedAt":"2026-11-18T15:00:00Z",
            "data":{"slateDate":SLATE,"playerId":FINISHER,
                    "sourceType":SOURCE_TYPE,"events":[e]}}}
        self.assertEqual(shooter_mechanism(player,{},SLATE)["historicalGoalActorChain"],[])

    def test_assist_is_not_goal_for_other_player(self):
        e={"gameId":GAME,"date":DATE,"eventId":"89","sourceType":SOURCE_TYPE,
            "shooterId":FINISHER,"scorerPlayerId":FINISHER,
            "assist1PlayerId":FEEDER,"type":"goal","shotType":"wrist",
            "x":75,"y":8,"sourceUrl":URL}
        feeder={"id":FEEDER,"shotMechanism":{
            "sourceUrl":URL,"observedAt":"2026-11-18T15:00:00Z",
            "data":{"slateDate":SLATE,"playerId":FEEDER,
                    "sourceType":SOURCE_TYPE,"events":[e]}}}
        self.assertFalse(shooter_mechanism(feeder,{},SLATE)["ownCreditedShotTypeGoals"])
        self.assertFalse(shooter_mechanism(feeder,{},SLATE)["historicalGoalActorChain"])


if __name__=="__main__":
    unittest.main()
