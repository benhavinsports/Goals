import json
import tempfile
import unittest
from pathlib import Path

from nhl_true_blender_engine.scouting_ledger import load, save


def goal(game, event, date, scorer, goalie, archetype, lane, action, target, published):
    return {
        "gameId": game, "eventId": event, "date": date,
        "shooterId": scorer, "goalieId": goalie,
        "source": f"https://api-web.nhle.com/v1/gamecenter/{game}/play-by-play",
        "published_at": published,
        "shooterArchetype": archetype,
        "shooterArchetypeSource": "https://www.nhl.com/news/dated-game-recap",
        "edgeArea": lane,
        "edgeAreaSource": "https://www.nhl.com/news/dated-game-recap",
        "finishingAction": action,
        "goalieTarget": target,
        "shooterHandedness": "L",
        "shooterHandednessSource": "https://api-web.nhle.com/v1/player/11/landing",
        "shooterHandednessPublishedAt": published,
    }


class ScoutingLedgerMerge(unittest.TestCase):
    def test_save_unions_previous_events_hands_and_edge_areas(self):
        old = goal("2026020001", "1", "2026-12-12", "11", "12",
                   "rebound_finisher", "crease", "tip", "five_hole",
                   "2026-12-12T12:00:00Z")
        current = goal("2026020002", "2", "2026-12-13", "11", "12",
                       "rush_finisher", "high_slot", "wrist", "glove_side",
                       "2026-12-14T11:00:00Z")
        previous = {
            "schema_version": 1, "as_of": "2026-12-13T12:00:00Z", "date": "2026-12-13",
            "skaters": {"11": {
                "name": "Scorer", "position": "C", "goals": [old],
                "hands": [{"hand": "R", "source": "https://api-web.nhle.com/v1/player/11/landing",
                           "published_at": "2026-12-13T10:00:00Z"}],
                "edge": {"source": "https://api-web.nhle.com/v1/edge/skater-shot-location-detail/11/20262027/2",
                         "published_at": "2026-12-13T10:00:00Z",
                         "areas": {"crease": {"goals": 1, "sog": 4},
                                   "high_slot": {"goals": 1, "sog": 5}}},
            }},
            "goalies": {"12": {
                "name": "Goalie", "concessions": [old],
                "edge": {"source": "https://api-web.nhle.com/v1/edge/goalie-shot-location-detail/12/20262027/2",
                         "published_at": "2026-12-13T10:00:00Z",
                         "areas": {"crease": {"shotsAgainst": 5, "saves": 3, "goalsAgainst": 2}}},
            }},
        }
        ledger = {
            "as_of": "2026-12-14T12:00:00Z",
            "slate": {"date": "2026-12-14"},
            "historicalOfficialPbpEvents": [{
                "type": "goal", "credited": True, "emptyNet": False, **current,
            }],
            "skater_edge_profiles": {"11": {
                "source": "https://api-web.nhle.com/v1/edge/skater-shot-location-detail/11/20262027/2",
                "published_at": "2026-12-14T11:00:00Z",
                "areas": {"high_slot": {"goals": 3, "sog": 9},
                          "low_slot": {"goals": 1, "sog": 2}},
            }},
            "goalie_edge_profiles": {"12": {
                "source": "https://api-web.nhle.com/v1/edge/goalie-shot-location-detail/12/20262027/2",
                "published_at": "2026-12-14T11:00:00Z",
                "areas": {"low_slot": {"shotsAgainst": 8, "saves": 5, "goalsAgainst": 3}},
            }},
        }
        roster = [{
            "player_id": "11", "player": "Scorer", "position": "C", "shoots": "L",
            "shoots_source": "https://api-web.nhle.com/v1/player/11/landing",
            "shoots_published_at": "2026-12-14T11:00:00Z",
        }]

        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "scouting-ledger.json"
            coverage = save(ledger, roster, path, previous_data=previous)
            merged = load(path, ledger["as_of"], ledger["slate"]["date"])

        self.assertEqual(len(merged["skaters"]["11"]["goals"]), 2)
        self.assertEqual(len(merged["goalies"]["12"]["concessions"]), 2)
        self.assertEqual({e["gameId"] for e in merged["skaters"]["11"]["goals"]},
                         {"2026020001", "2026020002"})
        self.assertEqual(set(merged["skaters"]["11"]["edge"]["areas"]),
                         {"crease", "high_slot", "low_slot"})
        self.assertEqual(merged["skaters"]["11"]["edge"]["areas"]["high_slot"]["goals"], 3)
        self.assertEqual(set(merged["goalies"]["12"]["edge"]["areas"]), {"crease", "low_slot"})
        self.assertEqual({h["hand"] for h in merged["skaters"]["11"]["hands"]}, {"L", "R"})
        self.assertEqual(merged["skaters"]["11"]["documented_archetypes"],
                         {"rebound_finisher": 1, "rush_finisher": 1})
        self.assertEqual(merged["goalies"]["12"]["net_entry_concessions"],
                         {"five_hole": 1, "glove_side": 1})
        self.assertEqual(coverage["scorer_goal_events"], 2)
        self.assertEqual(coverage["goalie_concession_events"], 2)

    def test_repeated_snapshot_is_idempotent(self):
        event = goal("2026020002", "2", "2026-12-13", "11", "12",
                     "rush_finisher", "high_slot", "wrist", "glove_side",
                     "2026-12-14T11:00:00Z")
        ledger = {"as_of": "2026-12-14T12:00:00Z", "slate": {"date": "2026-12-14"},
                  "historicalOfficialPbpEvents": [{"credited": True, "emptyNet": False, **event}]}
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "scouting-ledger.json"
            first = save(ledger, [], path)
            second = save(ledger, [], path)
            merged = load(path, ledger["as_of"], ledger["slate"]["date"])
        self.assertEqual(first["scorer_goal_events"], 1)
        self.assertEqual(second["scorer_goal_events"], 1)
        self.assertEqual(len(merged["skaters"]["11"]["goals"]), 1)
        self.assertEqual(len(merged["goalies"]["12"]["concessions"]), 1)


if __name__ == "__main__":
    unittest.main()
