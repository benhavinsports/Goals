import unittest
from unrestricted.g2_edge_research import collect, merge_scouting_events

class G2EdgeResearch(unittest.TestCase):
    def test_saved_scouting_annotations_join_without_replacing_saved_ledger(self):
        source = "https://api-web.nhle.com/v1/gamecenter/2026020001/play-by-play"
        recap = "https://www.nhl.com/news/dated-game-recap"
        saved_event = {
            "gameId": "2026020001", "eventId": "10", "date": "2026-12-12",
            "shooterId": "8470001", "goalieId": "8470002",
            "source": source, "published_at": "2026-12-13T12:00:00Z",
            "annotation_source": recap,
            "finishingAction": "tip", "goalieTarget": "five_hole",
            "edgeArea": "crease", "edgeAreaSource": recap,
            "shooterArchetype": "rebound_finisher", "shooterArchetypeSource": recap,
            "shooterHandedness": "L",
            "shooterHandednessSource": "https://api-web.nhle.com/v1/player/8470001/landing",
            "shooterHandednessPublishedAt": "2026-12-12T12:00:00Z",
        }
        saved = {
            "as_of": "2026-12-13T12:00:00Z", "date": "2026-12-13",
            "skaters": {"8470001": {"goals": [saved_event]}},
            "goalies": {"8470002": {"concessions": [saved_event]}},
        }
        current_event = {
            "type": "goal", "credited": True, "emptyNet": False,
            "gameId": "2026020001", "eventId": "10",
            "shooterId": "8470001", "goalieId": "8470002",
            "source": source, "published_at": "2026-12-14T10:00:00Z",
        }
        ledger = {
            "as_of": "2026-12-14T10:00:00Z",
            "scouting_ledger": saved,
            "historicalOfficialPbpEvents": [current_event],
        }

        summary = merge_scouting_events(ledger, [])

        self.assertEqual(ledger["scouting_ledger"], saved)
        self.assertEqual(current_event["finishingAction"], "tip")
        self.assertEqual(current_event["goalieTarget"], "five_hole")
        self.assertEqual(current_event["edgeArea"], "crease")
        self.assertEqual(current_event["shooterArchetype"], "rebound_finisher")
        self.assertEqual(current_event["shooterHandedness"], "L")
        self.assertGreaterEqual(summary["event_fields_joined"], 5)
        self.assertEqual(summary["event_fields_conflicted"], 0)
        self.assertTrue(current_event["saved_ledger_annotation_sources"]["shooterArchetype"])

    def test_archetype_without_its_own_source_is_not_promoted_from_official_pbp(self):
        source = "https://api-web.nhle.com/v1/gamecenter/2026020001/play-by-play"
        saved_event = {
            "gameId": "2026020001", "eventId": "10", "shooterId": "8470001",
            "goalieId": "8470002", "source": source,
            "published_at": "2026-12-13T12:00:00Z",
            "shooterArchetype": "rebound_finisher",
        }
        saved = {
            "as_of": "2026-12-13T12:00:00Z", "date": "2026-12-13",
            "skaters": {"8470001": {"goals": [saved_event]}},
            "goalies": {"8470002": {"concessions": [saved_event]}},
        }
        event = {"gameId": "2026020001", "eventId": "10",
                 "shooterId": "8470001", "goalieId": "8470002",
                 "source": source, "published_at": "2026-12-14T10:00:00Z"}
        ledger = {"as_of": "2026-12-14T10:00:00Z", "scouting_ledger": saved,
                  "historicalOfficialPbpEvents": [event]}

        summary = merge_scouting_events(ledger, [])

        self.assertNotIn("shooterArchetype", event)
        self.assertEqual(summary["event_fields_joined"], 0)
        self.assertEqual(summary["event_fields_conflicted"], 0)


    def test_conflicting_saved_event_annotations_remain_visible_and_unjoined(self):
        source = "https://api-web.nhle.com/v1/gamecenter/2026020001/play-by-play"
        first = {
            "gameId": "2026020001", "eventId": "10", "shooterId": "8470001",
            "goalieId": "8470002", "source": source,
            "published_at": "2026-12-13T12:00:00Z",
            "annotation_source": "https://www.nhl.com/news/dated-game-recap",
            "goalieTarget": "five_hole",
        }
        second = {**first, "goalieTarget": "glove_side"}
        saved = {
            "as_of": "2026-12-13T12:00:00Z", "date": "2026-12-13",
            "skaters": {"8470001": {"goals": [first]}},
            "goalies": {"8470002": {"concessions": [second]}},
        }
        event = {"gameId": "2026020001", "eventId": "10",
                 "shooterId": "8470001", "goalieId": "8470002",
                 "source": source, "published_at": "2026-12-14T10:00:00Z"}
        ledger = {"as_of": "2026-12-14T10:00:00Z", "scouting_ledger": saved,
                  "historicalOfficialPbpEvents": [event]}

        summary = merge_scouting_events(ledger, [])

        self.assertNotIn("goalieTarget", event)
        self.assertEqual(summary["event_fields_conflicted"], 1)
        self.assertEqual(ledger["scouting_join_conflicts"][0]["field"], "goalieTarget")


    def test_uses_slate_season_endpoint_and_own_goals_by_zone(self):
        seen=[]
        def fetch(url):
            seen.append(url)
            return {"data":{"player":{"id": "p1"},"shotLocationDetails":[
                {"area":"High Slot","goals":2,"sog":7},
                {"area":"R Circle","goals":0,"sog":4},
            ]}}
        profiles, receipt=collect([{"player_id":"p1"}],"2026-12-11",
                                  fetch=fetch,observed_at=lambda:"2026-12-11T16:00:00Z")
        self.assertEqual(seen,["https://api-web.nhle.com/v1/edge/skater-shot-location-detail/p1/20262027/2"])
        self.assertEqual(profiles["p1"]["areas"]["high_slot"]["goals"],2)
        self.assertEqual(profiles["p1"]["areas"]["r_circle"]["goals"],0)
        self.assertEqual(receipt["collected"],1)

    def test_rejects_player_identity_mismatch(self):
        profiles, receipt=collect([{"player_id":"p1"}],"2026-12-11",
                                  fetch=lambda url:{"data":{"player":{"id":"wrong"},"shotLocationDetails":[]}})
        self.assertNotIn("p1",profiles)
        self.assertIn("player ID mismatch",receipt["failed"]["p1"])

    def test_edge_404_with_empty_official_game_log_is_explicit_no_tracking_not_zero_goals(self):
        seen=[]
        def fetch(url):
            seen.append(url)
            if "/edge/" in url:
                raise RuntimeError("HTTP 404: not found")
            return {"data":{"gameLog":[]}}
        profiles, receipt=collect([{"player_id":"8481743"}],"2026-12-13",
                                  fetch=fetch,observed_at=lambda:"2026-12-13T16:40:00Z")
        self.assertEqual(profiles["8481743"]["status"],"NO_CURRENT_SEASON_TRACKING_DATA")
        self.assertEqual(profiles["8481743"]["areas"],{})
        self.assertIn("8481743",receipt["no_current_season_tracking"])
        self.assertNotIn("8481743",receipt["failed"])
        self.assertEqual(len(seen),2)

    def test_edge_404_with_current_season_games_remains_unresolved_failure(self):
        def fetch(url):
            if "/edge/" in url:
                raise RuntimeError("HTTP 404: not found")
            return {"data":{"gameLog":[{"gameId":"2026020500"}]}}
        profiles, receipt=collect([{"player_id":"p1"}],"2026-12-11",fetch=fetch)
        self.assertNotIn("p1",profiles)
        self.assertIn("p1",receipt["failed"])

if __name__=="__main__":
    unittest.main()
