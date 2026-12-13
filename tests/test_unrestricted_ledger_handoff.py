from datetime import datetime, timezone
import unittest
from unrestricted.ledger_handoff import (
    archetype_decision, connect_goal_events, ledgers_by_id, profile_labels, target_archetypes,
)


class LedgerHandoff(unittest.TestCase):
    def test_tags_do_not_require_scorer_goal_in_target_area(self):
        target = [{"archetype":"rebound_finisher"}]
        for known in (["rebound_finisher"], ["other", "rebound_finisher"]):
            self.assertEqual(archetype_decision(known, target)["decision"], "PASS")
        self.assertEqual(archetype_decision(["interior_receiver"], target)["decision"], "ELIMINATED")
        self.assertEqual(archetype_decision([], target)["decision"], "PENDING")
        self.assertEqual(archetype_decision(["rebound_finisher"], [])["decision"], "PENDING")

    def test_saved_tags_and_events_are_dated_and_joined_by_exact_ids(self):
        cutoff = datetime(2026, 12, 12, 12, tzinfo=timezone.utc)
        goal = {"gameId":"2026020123", "eventId":1, "shooterId":123, "goalieId":456}
        saved = {**goal, "published_at":"2026-12-11T12:00:00Z",
                 "source":"https://www.nhl.com/game", "goalieTarget":"blocker_side",
                 "shooterArchetype":"rebound_finisher", "shooterArchetypeSource":"https://www.nhl.com/game",
                 "edgeArea":"l_circle", "edgeAreaSource":"https://www.nhl.com/game"}
        other = {**saved, "shooterId":999, "goalieTarget":"glove_side"}
        future = {**saved, "goalieTarget":"five_hole", "published_at":"2026-12-13T00:00:00Z"}
        index = ledgers_by_id({"verified_goal_event_ledger":[saved, other, future]}, {}, cutoff)
        joined, = connect_goal_events([goal], index)
        self.assertEqual(joined["goalieTarget"], "blocker_side")
        self.assertEqual(target_archetypes([joined], "l_circle")[0]["archetype"], "rebound_finisher")
        self.assertFalse(target_archetypes([joined], "r_circle"))
        self.assertEqual(profile_labels({"as_of":"2026-12-11", "documented_archetype_labels":["rebound finisher"]}, {"goals":[saved]}, cutoff), ["rebound_finisher"])

    def test_conflicting_targets_do_not_create_false_evidence(self):
        g = {"gameId":"g", "eventId":1, "shooterId":123, "goalieId":456}
        rows = [{"source":"https://www.nhl.com/game", "goalieTarget":t}
                for t in ("glove_side", "five_hole")]
        joined, = connect_goal_events([g], {("g","1","123","456"): rows})
        self.assertNotIn("goalieTarget", joined)

    def test_g0_uses_current_dated_edge_profiles_when_permanent_profile_is_stale_or_empty(self):
        from unrestricted.run_g0_g10 import run
        as_of = "2026-12-12T12:00:00Z"
        game = {"game_id": "g", "date": "2026-12-12", "start_utc": "2026-12-12T18:00:00Z",
                "away_team": "A", "home_team": "B", "away_goalie": "a", "home_goalie": "b",
                "mode": "projected", "source": "roster", "published_at": as_of}
        weak = {"source": "https://api-web.nhle.com/v1/edge/goalie-shot-location-detail/a/20262027/2",
                "published_at": as_of,
                "areas": {"high_slot": {"goalsAgainst": 1, "saves": 4, "shotsAgainst": 5,
                                        "savePctg": .8, "leaguePercentile": .05}}}
        stronger = {"source": "https://api-web.nhle.com/v1/edge/goalie-shot-location-detail/b/20262027/2",
                    "published_at": as_of,
                    "areas": {"high_slot": {"goalsAgainst": 1, "saves": 9, "shotsAgainst": 10,
                                            "savePctg": .9, "leaguePercentile": .5}}}
        trace = run({"as_of": as_of, "mode":"projected", "whole_slate": True,
                     "slate": {"game_ids":["g"], "date":"2026-12-12", "source":"schedule", "published_at":as_of},
                     "games": [game], "goalie_edge_profiles": {"a": weak, "b": stronger},
                     "permanent_player_profiles": {"goalies": {}, "skaters": {}},
                     "permanent_g0_g2": True}, [], "2026-12-12")["gate_trace"]
        self.assertEqual(trace["G0"]["records"][0]["target_goalie"], "a")
        self.assertEqual(trace["G0"]["records"][0]["attacking_side"], "home")
        self.assertTrue(trace["G1"]["records"])

    def test_goalie_concession_uses_saved_goalie_and_scorer_ids(self):
        from unrestricted.ledger_handoff import concession_styles
        as_of = datetime(2026, 12, 12, 12, tzinfo=timezone.utc)
        profile = {"hand_position_concession_events": [{"gameId": "2026020100", "eventId": 3,
            "goalie_id": "2", "shooter_id": "1", "date": "2026-12-11", "target_lane": "high slot",
            "source": "https://www.nhl.com/game"}]}
        ledger = {"as_of": "2026-12-11T12:00:00Z", "skaters": {"1": {
            "documented_archetype_labels": ["rebound finisher"]}}}
        rows = concession_styles(profile, ledger, {}, "2", "high_slot", as_of)
        self.assertEqual([row["archetype"] for row in rows], ["rebound_finisher"])
        self.assertEqual(concession_styles(profile, ledger, {}, "3", "high_slot", as_of), [])
        self.assertEqual(concession_styles(profile, ledger, {}, "2", "crease", as_of), [])

    def test_zone_snapshot_is_permanent_and_as_of(self):
        from unrestricted.ledger_handoff import saved_goalie_zones
        as_of = datetime(2026, 12, 12, 12, tzinfo=timezone.utc)
        row = {"shots": 5, "saves": 4, "goals": 1, "save_pct": .8, "league_percentile": .05}
        snap = {"as_of": "2026-12-11T06:00:00Z", "source": "NHL EDGE archive", "zones": {"High Slot":row}}
        profiles = {"goalies": {"valid": {"latest_goalie_edge_zone_profile":snap},
                                "future": {"latest_goalie_edge_zone_profile":dict(snap, as_of="2026-12-13")}}}
        result = saved_goalie_zones(profiles, as_of)
        self.assertEqual(set(result), {"valid"})
        self.assertEqual(result["valid"]["areas"]["high_slot"]["goalsAgainst"],1)

    def test_live_entry_path_uses_saved_archetype_not_player_lane(self):
        from test_unrestricted_sequential_elimination import fixture, AS_OF, DAY, BIOS, NHL
        from unrestricted.run_g0_g10 import run
        ledger, roster = fixture()
        snap = lambda rate, saves: {"as_of": AS_OF, "source": NHL, "zones": {"high_slot":{
            "shots": 10, "saves": saves, "goals": 10 - saves, "save_pct": saves/10,
            "league_percentile": rate}}}
        ledger["permanent_player_profiles"] = {
            "as_of": AS_OF, "goalies": {"HG": {"latest_goalie_edge_zone_profile": snap(.8,9)},
             "AG": {"latest_goalie_edge_zone_profile": snap(.1,5), "hand_position_concession_events":[
                 {"gameId":"goalie-ag", "eventId":"1", "date":"2026-12-07", "goalie_id":"AG",
                  "shooter_id":"opponent1", "target_lane":"high_slot", "source":NHL}]}},
            "skaters": {pid:{"shooting_hand":"L", "position":"C", "position_group":"forward",
                            "handedness_evidence":[{"hand":"L", "source": BIOS}],
                            "documented_archetype_labels":[tag]}
                        for pid,tag in {"opponent1":"rebound_finisher","opponent2":"rebound_finisher",
                                        "opponent5":"rebound_finisher","p0":"rebound_finisher",
                                        "p2":"interior_receiver"}.items()},
        }
        # p0 has no own tracked lane goal, p2 does. Only the tags determine G2.
        ledger["skater_edge_profiles"] = {"p2":{"areas":{"high_slot":{"goals":4}}, "source":NHL}}
        out = run(ledger, roster, DAY)["gate_trace"]
        self.assertEqual(out["G0"]["records"][0]["target_goalie"], "AG")
        rows = {p["player_id"]:p["decision"] for p in out["G2"]["records"]}
        self.assertEqual(rows["p0"], "PASS")
        self.assertEqual(rows["p2"], "ELIMINATED")
        self.assertEqual(rows["p1"], "PENDING")
        self.assertEqual(out["G3"]["records"][0]["hand_position_bucket"], "L-F")
        self.assertTrue(out["G3"]["records"][0]["advanced"])
