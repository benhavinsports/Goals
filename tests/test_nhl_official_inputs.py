from copy import deepcopy
import unittest

from unrestricted.nhl_official_inputs import normalize_goals, normalize_schedule

NOW = "2026-12-03T13:00:00Z"
SRC = "https://api-web.nhle.com/v1/fixture"

def game():
    return {"id": 1, "gameDate": "2026-12-02", "gameState": "OFF",
            "startTimeUTC": "2026-12-03T00:30:00Z",
            "awayTeam": {"id": 8, "abbrev": "MTL", "score": 1},
            "homeTeam": {"id": 14, "abbrev": "TBL", "score": 0},
            "plays": [{"eventId": 5, "typeDescKey": "goal",
                       "periodDescriptor": {"periodType": "REG", "number": 1},
                       "situationCode": "1551", "details": {"xCoord": 74, "yCoord": -2,
                       "goalieInNetId": 400, "scoringPlayerId": 100, "assist1PlayerId": 200,
                       "eventOwnerTeamId": 8, "shotType": "snap"}}]}

class Inputs(unittest.TestCase):
    def parse(self, p):
        return normalize_goals(p, 1, "2026-12-02", NOW, SRC)
    def test_assist_and_shot_origin_stay_separate(self):
        row, = self.parse(game())
        self.assertEqual((row["shooterId"], row["goalieId"], row["assistIds"]), (100, 400, [200]))
        self.assertEqual(row["shot_origin_xy"], [74, -2])
        for absent in ("goalieTarget", "finishingAction", "opportunityOrigin", "published_at"):
            self.assertNotIn(absent, row)
    def test_keeps_official_strength_from_the_scoring_teams_perspective(self):
        for code, away, home in [("1551", "EV", "EV"), ("1451", "PK", "PP"),
                                 ("1541", "PP", "PK"), ("1431", "PP", "PK"),
                                 ("0651", None, None), ("", None, None)]:
            for side, expected in [("awayTeam", away), ("homeTeam", home)]:
                with self.subTest(code=code, side=side):
                    p = game()
                    p[side]["score"] = 1
                    p["homeTeam" if side == "awayTeam" else "awayTeam"]["score"] = 0
                    p["plays"][0]["details"]["eventOwnerTeamId"] = p[side]["id"]
                    p["plays"][0]["situationCode"] = code
                    self.assertEqual(self.parse(p)[0].get("strength"), expected)

    def test_shootout_tally_excludes_shooter(self):
        p = game()
        p["homeTeam"]["score"] = 2
        home_reg = deepcopy(p["plays"][0])
        home_reg["eventId"] = 6
        home_reg["details"]["eventOwnerTeamId"] = 14
        home_so = deepcopy(home_reg)
        home_so["eventId"] = 7
        home_so["periodDescriptor"]["periodType"] = "SO"
        p["plays"] += [home_reg, home_so]
        p["gameOutcome"] = {"lastPeriodType": "SO"}
        self.assertEqual([x["eventId"] for x in self.parse(p)], [5, 6])
    def test_goalie_absence_is_not_proof_of_empty_net(self):
        p = game()
        del p["plays"][0]["details"]["goalieInNetId"]
        self.assertIsNone(self.parse(p)[0]["emptyNet"])
        p["plays"][0]["situationCode"] = "1560"
        self.assertIs(self.parse(p)[0]["emptyNet"], True)
    def test_live_wrong_score_and_duplicate_fail(self):
        for change in ("live","score","duplicate"):
            p = game()
            if change == "live":
                p["gameState"] = "LIVE"
            elif change == "score":
                p["awayTeam"]["score"] = 2
            else:
                p["plays"] += p["plays"]
            with self.assertRaises(ValueError, msg=change):
                self.parse(p)
    def test_schedule_keeps_slate_date_across_utc_midnight(self):
        gs = normalize_schedule({"currentDate": "2026-12-02", "games": [game()]}, "2026-12-02", NOW, SRC)
        self.assertEqual((gs[0]["date"], gs[0]["start_utc"]), ("2026-12-02","2026-12-03T00:30:00Z"))
        self.assertNotIn("home_goalie", gs[0])
