import unittest

from unrestricted.run_g0_g10 import resolve_collectively


class Gate9LinkedAlignmentTest(unittest.TestCase):
    def test_creation_must_belong_to_the_aligned_goal_not_merely_same_player(self):
        players = [{"game_id": str(i), "player_id": str(i)} for i in range(3)]
        other = {"game_id": "0", "player_id": "other"}

        def build(p, same_goal):
            own = dict(gameId=f"own-{p['player_id']}", eventId="1", goalZone="inner_slot",
                       finishingAction="wrist", goalieTarget="glove_side")
            against = dict(gameId=f"against-{p['game_id']}", eventId="1", goalZone="inner_slot",
                           finishingAction="wrist", goalieTarget="glove_side")
            route = dict(unit="EV:F2", g0_lane="low_slot", action="wrist", target="glove_side",
                         creation="", origin="", scorer_goals=[own], goalie_goals=[against], defense_goals=[],
                         facts=dict(shooting_orientation=True, deployment=True, defense=True,
                                    puck_creation=True, independent_recipient=False),
                         creation_evidence=dict(status="SUPPORTED",
                                                goal_event_ids=[[own["gameId"], "1" if same_goal else "2"]]))
            conclusion = dict(scorer_owned_goal_events=[[own["gameId"], "1"]],
                              goalie_concession_events=[[against["gameId"], "1"]])
            return p, route, conclusion

        rows = [build(p, True) for p in players] + [build(other, False)]
        trace = []
        selected = resolve_collectively(players + [other], reversed(rows),
                                       lambda _, **row: trace.append(row))
        self.assertEqual([p["player_id"] for p in selected], ["0", "1", "2"])
        match = next(r for r in trace if r.get("matchup_game_id") == "0")
        self.assertEqual(match["matchup_frontier"], [["0", "0"], ["0", "other"]])
        self.assertEqual(match["integrated_alignment_candidates"], [["0", "0"]])
        # Input order and repeated hypotheses cannot turn two equally linked
        # routes into a unique winner.
        rows[-1] = build(other, True)
        self.assertEqual(resolve_collectively(players + [other], rows + rows, lambda *_, **__: None), [])
