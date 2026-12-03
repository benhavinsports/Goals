from copy import deepcopy
import unittest
from unrestricted.run_from_nhl import build_ledger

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
