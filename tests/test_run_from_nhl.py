from copy import deepcopy
import unittest
from unrestricted.run_from_nhl import build_ledger, derive_projected_route_inputs
from unrestricted.unrestricted_blender import current_routes

DATE = "2026-12-03"
NOW = "2026-12-03T17:00:00Z"
GAME = {"game_id": "33", "date": DATE, "home_team": "MTL", "away_team": "TOR",
        "start_utc": "2026-12-04T00:00:00Z", "observed_at": NOW, "source": "https://api-web.nhle.com/v1/score/2026-12-03"}
PAST = {"gameId": "32", "eventId": 8, "date": "2026-12-01", "shooterId": 11, "goalieId": 12,
        "source": "https://api-web.nhle.com/v1/gamecenter/32/play-by-play", "observed_at": NOW}
CAP = {"date": DATE, "observed_at": NOW, "official_schedule": [GAME],
       "historicalOfficialPbpEvents": [PAST]}
ANN = {"gameId": 32, "eventId": 8, "date": PAST["date"], "shooterId": 11, "goalieId": 12,
       "source": "https://www.nhl.com/fixture", "published_at": "2026-12-02T16:00:00Z",
       "goalieTarget": "blocker", "finishingAction": "one_timer"}
EV = {"date": DATE, "mode": "projected", "historical_goal_annotations": [ANN]}

class JoinTest(unittest.TestCase):
    def test_no_roster_or_route_is_fabricated(self):
        ledger, roster = build_ledger(CAP, {}, "projected")
        self.assertEqual(ledger["slate"]["game_ids"], ["33"])
        self.assertEqual(roster, [])
        self.assertTrue(ledger["games"][0]["schedule_only"])
        self.assertNotIn("home_goalie", ledger["games"][0])
        self.assertNotIn("goalieTarget", ledger["historicalOfficialPbpEvents"][0])

    def test_goal_event_join_preserves_both_sources_and_cutoff(self):
        ledger, _ = build_ledger(CAP, EV, "projected")
        goal, = ledger["historicalOfficialPbpEvents"]
        self.assertEqual(goal["official_source"], PAST["source"])
        self.assertEqual(goal["annotation_source"], ANN["source"])
        self.assertEqual(goal["goalieTarget"], "blocker")
        self.assertEqual(goal["published_at"], NOW)

    def test_projected_route_inputs_require_credited_goal_annotation_and_current_unit(self):
        game={"game_id":"33","date":DATE,"home_team":"MTL","away_team":"TOR",
              "start_utc":"2026-12-04T00:00:00Z","source":"https://nhl.com/game",
              "published_at":"2026-12-03T16:00:00Z","mode":"projected"}
        ledger={
            "as_of":"2026-12-03T17:00:00Z","mode":"projected",
            "slate":{"date":DATE},"games":[game],
            "historicalOfficialPbpEvents":[{
                "type":"goal","credited":True,"emptyNet":False,
                "gameId":"32","eventId":"8","date":"2026-12-01",
                "shooterId":"11","goalieId":"12","assist1PlayerId":"13",
                "finishingAction":"one_timer","goalieTarget":"blocker",
                "delivery":"stretch_pass","opportunityOrigin":"rush",
                "defensiveBreakdown":"behind_coverage",
                "source":"https://www.nhl.com/recap","annotation_source":"https://www.nhl.com/recap",
                "published_at":"2026-12-03T16:30:00Z",
            }],
            "opportunities":[],"deployments":[],
        }
        roster=[
            {"game_id":"33","team":"TOR","player_id":"11","player":"Scorer",
             "projected_unit":"F1","unit_source":"https://www.nhl.com/projected-lineups",
             "source":"https://www.nhl.com/projected-lineups",
             "published_at":"2026-12-03T16:00:00Z","mode":"projected","shoots":"left"},
            {"game_id":"33","team":"TOR","player_id":"13","player":"Assist",
             "projected_unit":"F1","unit_source":"https://www.nhl.com/projected-lineups",
             "source":"https://www.nhl.com/projected-lineups",
             "published_at":"2026-12-03T16:00:00Z","mode":"projected","shoots":"right"},
        ]
        plays,roles=derive_projected_route_inputs(ledger,roster)
        self.assertEqual(len(plays),1)
        self.assertEqual(plays[0]["historical_goal_reference"]["eventId"],"8")
        self.assertTrue(plays[0]["not_current_role_confirmation"])
        self.assertEqual({(r["player_id"],r["role"]) for r in roles},
                         {("11","finisher"),("13","setup")})
        ledger["opportunities"]=plays
        ledger["deployments"]=roles
        routes=current_routes(ledger,roster,DATE)
        self.assertEqual(routes[("33","TOR","11")][0]["status"],"projected_candidate")

    def test_no_projected_unit_or_no_goalie_target_means_no_route(self):
        ledger={
            "as_of":"2026-12-03T17:00:00Z","mode":"projected",
            "slate":{"date":DATE},
            "games":[{"game_id":"33","date":DATE,"start_utc":"2026-12-04T00:00:00Z"}],
            "historicalOfficialPbpEvents":[{
                "type":"goal","credited":True,"emptyNet":False,"gameId":"32","eventId":"8",
                "date":"2026-12-01","shooterId":"11","goalieId":"12",
                "finishingAction":"one_timer","goalieTarget":None,
                "source":"https://www.nhl.com/recap","published_at":"2026-12-03T16:30:00Z",
            }],
        }
        roster=[{"game_id":"33","team":"TOR","player_id":"11","published_at":"2026-12-03T16:00:00Z",
                 "source":"https://www.nhl.com/roster","mode":"projected"}]
        plays,roles=derive_projected_route_inputs(ledger,roster)
        self.assertEqual(plays,[])
        self.assertEqual(roles,[])

    def test_wrong_event_wrong_goalie_and_future_annotation_are_rejected(self):
        for key, value in (("eventId", 99), ("goalieId", 23), ("published_at", "2026-12-04T03:00:00Z")):
            evidence = deepcopy(EV)
            evidence["historical_goal_annotations"][0][key] = value
            with self.assertRaises(ValueError):
                build_ledger(CAP, evidence, "projected")

    def test_wrong_stage_or_matchup_rejected(self):
        with self.assertRaises(ValueError):
            build_ledger(CAP, EV, "confirmed")
        with self.assertRaises(ValueError):
            build_ledger(CAP, {**EV, "games": [{**GAME, "home_team": "OTT"}]}, "projected")
