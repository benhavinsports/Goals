import unittest

from unrestricted.g9_approaches import tally
from unrestricted.grade_issued import grade
from unrestricted.ledger_handoff import verified_finish_index, credited_styles


class IntegrityTests(unittest.TestCase):
    def test_complete_subsets_and_two_game_slate(self):
        pool = {str(i): {str(i+10): ({3 if i < 3 else 1}, False)} for i in range(4)}
        groups = [[(1, 1), (2, 1)]] * 5
        result = tally(pool, groups)
        self.assertEqual(result["groups"][0]["complete"], 5)
        self.assertEqual(result["groups"][0]["qualifying_game_counts"], {3: 1, 4: 1})
        self.assertEqual(len(result["approved"]), 3)
        pair = {k: pool[k] for k in ("0", "1")}
        self.assertEqual(len(tally(pair, groups, 2)["approved"]), 2)
        self.assertFalse(tally(pair, groups)["approved"])

    def test_exact_credit(self):
        stamp = "2026-12-21T16:00:00Z"
        goal = dict(date="2026-12-19", gameId=101, eventId=1, shooterId=12, goalieId=13,
                    opportunityOrigin="rebound", credited=True, source="ledger",
                    annotation_source="https://www.nhl.com/news/recap", published_at=stamp)
        def lookup(row, other=goal):
            data = dict(as_of=stamp, verified_goal_event_ledger=[other])
            return credited_styles([row], verified_finish_index(data, stamp), "12", stamp)
        self.assertEqual(lookup(goal)[0]["archetype"], "rebound_finisher")
        for change in (dict(emptyNet=True), dict(credited=False), dict(shooterId=14),
                       dict(goalieId=2), dict(annotation_source=None),
                       dict(published_at="2026-12-22T16:00:00Z")):
            self.assertFalse(lookup(dict(goal, **change)))
        self.assertFalse(lookup(goal, dict(goal, shooterArchetype="interior_receiver")))

    def test_final_only_and_perfect_card_only(self):
        card = dict(date="2026-12-20", verified=True,
                    core=[dict(game_id=i, player_id=i+10) for i in range(1, 4)])
        def fetch(url):
            i = int(url.split("/")[-2])
            return dict(id=i, gameState="FINAL", gameDate=card["date"],
                        homeTeam=dict(abbrev="AAA", id=1, score=1),
                        awayTeam=dict(abbrev="BBB", id=2, score=0),
                        rosterSpots=[dict(playerId=10+i), dict(playerId=55)],
                        plays=[dict(typeDescKey="goal", eventId=4,
                                    periodDescriptor=dict(periodType="OT"),
                                    details=dict(scoringPlayerId=i+10 if i<3 else 55,
                                                 eventOwnerTeamId=1))])
        self.assertEqual(grade(card, fetch)["result"], "LOSS")
        self.assertEqual(grade(card, fetch)["hits"], 2)
        self.assertEqual(grade(dict(card, core=card["core"][:2]), fetch)["result"], "WIN")
        self.assertIsNone(grade(dict(card, verified=False), fetch))
        with self.assertRaises(ValueError):
            grade(card, lambda u: dict(fetch(u), gameState="LIVE"))
