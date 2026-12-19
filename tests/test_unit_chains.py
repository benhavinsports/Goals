import unittest

from unrestricted.run_g0_g10 import (projected_tendency, unit_chains, utc_instant,
                                      valid_goals)

DAY = "2026-12-18"
TIME = DAY + "T12:00:00Z"
CUT = utc_instant(TIME)
LATE = DAY + "T12:00:01Z"
URL = "https://api-web.nhle.com/v1/gamecenter/1/play-by-play"
GOAL = dict(gameId="1", eventId="4", date="2026-12-10", type="goal", credited=True,
            shooterId="10", assist1PlayerId="20", assist2PlayerId="30", strength="EV",
            source=URL, published_at=TIME)
ROW = dict(game_id="3", mode="projected", team="CAR", projected_units=["EV:F1"],
           projected_unit="EV:F1", unit_source="https://example.org/unit",
           unit_published_at=TIME, source="https://example.org/roster", published_at=TIME)


class UnitChainTests(unittest.TestCase):
    def project(self, goals=None, helper=None, seed="2"):
        ledger = {"historicalOfficialPbpEvents": goals if goals is not None else [GOAL]}
        events, _ = valid_goals(ledger, CUT, DAY)
        roster = [dict(ROW, player_id="10"), helper or dict(ROW, player_id="20")]
        index = unit_chains(ledger, events, roster, CUT, DAY)
        return projected_tendency(index, "3", "CAR", "EV:F1", "10", seed)

    def test_primary_credit_distinct_game_and_duplicate(self):
        proof = self.project([GOAL, GOAL])["receiver_tendency"]
        self.assertEqual(proof["status"], "projected")
        self.assertEqual([x["event"] for x in proof["credits"]], [["1", "4"]])

    def test_seed_and_current_game_excluded(self):
        self.assertFalse(self.project(seed="1"))
        self.assertFalse(self.project([dict(GOAL, gameId="3")]))

    def test_secondary_only_never_counts(self):
        self.assertFalse(self.project(helper=dict(ROW, player_id="30")))
        self.assertFalse(self.project([dict(GOAL, assist1PlayerId=None, assist2PlayerId="20")]))

    def test_wrong_unit_side_or_strength(self):
        self.assertFalse(self.project([dict(GOAL, strength="PP")]))
        self.assertFalse(self.project(helper=dict(ROW, player_id="20", team="NYI")))
        self.assertFalse(self.project(helper=dict(ROW, player_id="20", projected_units=["EV:F2"])))

    def test_late_or_unverified(self):
        for change in (dict(published_at=LATE), dict(observed_at=LATE), dict(date=DAY),
                       dict(source="https://example.org"), dict(credited=False), dict(emptyNet=True)):
            self.assertFalse(self.project([{**GOAL, **change}]), change)
        self.assertFalse(self.project(helper=dict(ROW, player_id="20", unit_published_at=LATE)))

    def test_conflicting_credits_or_absent_history(self):
        self.assertFalse(self.project([GOAL, dict(GOAL, assist1PlayerId="40")]))
        self.assertFalse(self.project([]))


class FrozenStrengthTests(unittest.TestCase):
    card = dict(gameId="1", eventId="4", shooter_id="10", goalie_id="91",
                date=GOAL["date"], source=URL, strength="EV")

    def evidence(self, cards, stamp="2026-12-17", strength=None):
        goal = dict(GOAL, goalieId="91", strength=strength)
        ledger = dict(historicalOfficialPbpEvents=[goal],
                      permanent_player_profiles=dict(as_of=stamp, verified_goal_event_ledger=cards))
        roster = [dict(ROW, player_id=pid) for pid in ("10", "20")]
        events, _ = valid_goals(ledger, CUT, DAY)
        index = unit_chains(ledger, events, roster, CUT, DAY)
        return projected_tendency(index, "3", "CAR", "EV:F1", "10", "2")

    def test_legacy_and_current_exact_join(self):
        current = dict(gameId=1, eventId=4, shooterId=10, goalieId=91, date=GOAL["date"],
                       official_source=URL, published_at=TIME, strength="EV")
        for row, stamp in ((self.card, "2026-12-17"), (current, TIME)):
            result = self.evidence([row], stamp)
            credit = result["receiver_tendency"]["credits"][0]
            self.assertEqual(credit["strength_evidence"]["ledger_as_of"], stamp)

    def test_identity_mismatch_cannot_supply_strength(self):
        for k in ("gameId", "eventId", "shooter_id", "goalie_id", "date", "source"):
            self.assertFalse(self.evidence([{**self.card, k:"wrong"}]), k)

    def test_late_or_unknown_ledger_not_used(self):
        for stamp in (LATE, DAY, None, "unavailable"):
            self.assertFalse(self.evidence([self.card], stamp))
        for key in ("published_at", "observed_at"):
            self.assertFalse(self.evidence([{**self.card, key:LATE}]))

    def test_no_strength_inference_or_conflicting_strength(self):
        self.assertFalse(self.evidence([]))
        for opposite in ("PP", "SH", "PK"):
            other = dict(self.card, strength=opposite)
            self.assertFalse(self.evidence([self.card, other]))
            self.assertFalse(self.evidence([other], strength="EV"))


class AlignmentHistoryTests(unittest.TestCase):
    def selection(self, support, singles=2, partial=False):
        from unrestricted.run_g0_g10 import resolve_collectively
        players = [dict(game_id=str(i), player_id=str(i)) for i in range(singles+1)]
        players.append(dict(game_id="0", player_id="additional"))
        rows = []
        for p in players:
            pid = p["player_id"]
            own = dict(gameId="own"+pid, eventId="1", goalZone="inner_slot",
                       finishingAction="wrist", goalieTarget="glove_side")
            against = dict(own, gameId="against"+pid)
            route = dict(unit="EV:F2", g0_lane="low_slot", action="wrist", target="glove_side",
                         creation="", origin="", scorer_goals=[own], goalie_goals=[against],
                         defense_goals=[], facts=dict(shooting_orientation=True, deployment=True,
                         defense=True, puck_creation=True, independent_recipient=False),
                         creation_evidence=dict(status="SUPPORTED", goal_event_ids=[[own["gameId"],"1"]]))
            conclusion = dict(scorer_owned_goal_events=[[own["gameId"],"1"]],
                              goalie_concession_events=[[against["gameId"],"1"]])
            rows.append((p,route,conclusion))
            if pid in support:
                proof = dict(route, receiver_tendency={"status":"projected"})
                if partial:
                    proof["facts"] = dict(route["facts"], defense=False)
                rows.append((p,proof,conclusion))
        trace = []
        selected = resolve_collectively(players, reversed(rows), lambda _, **r:trace.append(r))
        return {p["player_id"] for p in selected}, [r for r in trace if "projected_unit_chain_resolution" in r]

    def test_unique_history_moves_only_the_aligned_matchup(self):
        ids, changes = self.selection({"additional"})
        self.assertEqual(ids, {"1", "2", "additional"})
        self.assertEqual(len(changes), 1)

    def test_ambiguous_and_missing_are_neutral(self):
        self.assertEqual(self.selection({"additional", "0"}), self.selection(set()))
        self.assertEqual(self.selection(set()), (set(), []))

    def test_no_cross_route_transfer(self):
        self.assertEqual(self.selection({"additional"}, partial=True), (set(), []))

    def test_full_core_preserved(self):
        self.assertEqual(self.selection({"0"}, singles=4), ({"1","2","3","4"}, []))
