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

    def test_contested_cards_recoverable_from_same_rule_receipts(self):
        from unrestricted.g9_approaches import complete_support
        pool = {"a": {"one": ({3}, False), "other": ({1}, True)},
                "b": {"two": ({3}, True), "another": ({2}, True)},
                "c": {"three": ({3}, False)}}
        report = tally(pool, [[(1, 1), (2, 1)]] * 5)["groups"][0]
        matches = {(g, p): int(bits, 16) for g, p, bits in report["qualifier_masks"]}
        cards = complete_support(matches, 3)
        self.assertEqual(cards[(("a","one"), ("b","two"), ("c","three"))], 2)
        self.assertEqual(cards[(("a","other"), ("b","another"), ("c","three"))], 0)
        self.assertEqual(sum(cards.values()), report["full_support"])
        self.assertEqual(report["resolved_support"], 1)

    def test_no_isolated_card_uses_full_qualifier_support(self):
        pool = {"a": {"one": ({3}, True), "x": ({1}, True), "y": ({2}, True)},
                "b": {"two": ({3}, True)}, "c": {"three": ({3}, True)}}
        result = tally(pool, [[(1, 1), (2, 1)]] * 5)
        self.assertEqual(result["groups"][0]["resolved_support"], 0)
        self.assertEqual(result["approved"], (("a","one"), ("b","two"), ("c","three")))

    def test_provider_rebound_requires_exact_credit(self):
        stamp = "2026-12-21T16:00:00Z"
        goal = dict(date="2026-12-19", gameId=101, eventId=1, shooterId=12, goalieId=13,
                    credited=True, source="ledger", published_at=stamp)
        provider = dict(source="https://moneypuck.com/data.htm", providerShotId="44", rebound=True)
        def read(**changes):
            row = dict(goal, moneyPuckGoalEvidence=provider)
            row.update(changes)
            data = dict(as_of=stamp, verified_goal_event_ledger=[row])
            return credited_styles([goal], verified_finish_index(data, stamp), "12", stamp)
        self.assertEqual(read()[0]["archetype"], "rebound_finisher")
        self.assertFalse(read(shooterId=99))
        self.assertFalse(read(opportunityOrigin="rush"))
        self.assertFalse(read(moneyPuckGoalEvidence=dict(provider, rebound=False)))
        self.assertFalse(read(field_reviews=[dict(field="opportunityOrigin", resolved=False)]))

    def test_official_recap_without_second_ledger_copy(self):
        stamp = "2026-12-20T14:00:00Z"
        source = "https://www.nhl.com/news/game-recap"
        goal = dict(type="goal", credited=True, emptyNet=False, shooterId=11, goalieId=3,
                    gameId=123, eventId=41, date="2026-12-18", published_at=stamp,
                    annotation_source=source, source=source, opportunityOrigin="rebound",
                    official_source="https://api-web.nhle.com/v1/gamecenter/123/play-by-play")
        self.assertEqual(credited_styles([goal], {}, "11", stamp)[0]["archetype"], "rebound_finisher")
        for edits in (dict(goalieId=None), dict(official_source="other"), dict(emptyNet=True),
                      dict(published_at="2026-12-21T14:00:00Z"), dict(credited=False)):
            self.assertFalse(credited_styles([dict(goal, **edits)], {}, "11", stamp))
        conflict = {("123","41"): [dict(goal, goalieId=5)]}
        self.assertFalse(credited_styles([goal], conflict, "11", stamp))

    def test_shared_support_exact_fraction_and_preserved_decision(self):
        from unrestricted.g9_approaches import shared_support
        reports = [dict(qualifier_masks=[["1","a","0x3"],["1","b","0x1"],
                                          ["2","c","0x3"],["3","d","0x3"]])]
        weights, scale = shared_support(reports, 3)
        self.assertEqual(sorted(2*n for n in weights.values()), [scale, 3*scale])
        pool = {"1":{"a":({1},False),"b":({2},False)},
                "2":{"c":({3},False)}, "3":{"d":({3},False)}}
        rules = [[(1,1)]*3, [(2,1)], [], [], []]
        result = tally(pool, rules)
        self.assertEqual(result["approved"][0], ("1","a"))
        self.assertEqual(result["decision_policy"], "unique_shared_rule_support")
        self.assertEqual(tally(pool, rules[::-1])["approved"],result["approved"])
        rules[2] = [(2,1)]
        self.assertEqual(tally(pool, rules)["approved"][0], ("1","b"))
