from copy import deepcopy
import unittest
from unrestricted.run_from_nhl import (build_ledger, choose_projected_goalie, collect_handedness, derive_projected_route_inputs, evidence_from_source_snapshot, instant, published_player_card_inputs, restrict_to_future_games)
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
    def test_credited_play_does_not_borrow_roles_from_other_plays_on_same_unit(self):
        base = dict(game_id="33", team="MTL", unit="PP:PP1", date=DATE,
                    published_at=NOW, source="https://www.nhl.com/fixture")
        method = "HISTORICAL_CREDITED_GOAL_CHAIN_JOINED_TO_DATED_PROJECTED_LINE_UNIT"
        actions = [dict(base, start_utc=GAME["start_utc"], action="snap",
                        finishing_role="finisher", setup_role="setup",
                        role_projection_method=method, setup_player_ids=[creator],
                        historical_goal_reference={"scorerId": finisher, "eventId": event})
                   for finisher, creator, event in (("11", "12", "8"), ("12", "13", "9"))]
        roles = [dict(base, player_id=player, role=role) for player, role in (
            ("11", "finisher"), ("12", "finisher"), ("12", "setup"), ("13", "setup"))]
        roster = [dict(base, player_id=player) for player in ("11", "12", "13")]
        routes = current_routes(dict(as_of=NOW, opportunities=actions, deployments=roles), roster, DATE)
        p11, = routes[("33", "MTL", "11")]
        self.assertEqual(p11["play"]["historical_goal_reference"]["eventId"], "8")
        self.assertEqual(p11["candidate_role"], "finisher")
        self.assertEqual(p11["status"], "projected_candidate")
        self.assertEqual(p11["finishing_player_ids"], ["11"])
        self.assertEqual(p11["setup_player_ids"], [])

        p12_routes = routes[("33", "MTL", "12")]
        by_event = {r["play"]["historical_goal_reference"]["eventId"]: r for r in p12_routes}
        self.assertEqual(set(by_event), {"9"})
        self.assertNotIn(("33", "MTL", "13"), routes)
        self.assertEqual(by_event["9"]["candidate_role"], "finisher")
        self.assertEqual(by_event["9"]["finishing_player_ids"], ["12"])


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

    def test_source_snapshot_builds_both_sides_full_roster_and_separate_ev_pp_units(self):
        snapshot={
            "date":DATE,
            "games":[{
                "id":"33","date":DATE,"away":"TOR","home":"MTL",
                "startUTC":"2026-12-04T00:00:00Z","gameState":"FUT",
                "officialSourceUrl":"https://api-web.nhle.com/v1/schedule/2026-12-03",
                "officialObservedAt":"2026-12-03T16:00:00Z",
                "goalies":{
                    "TOR":[{"sourceUrl":"https://nhl.com/goalies","observedAt":"2026-12-03T16:00:00Z",
                            "data":{"goalieId":"g1","status":"EXPECTED","projectedPreferred":True}}],
                    "MTL":[{"sourceUrl":"https://nhl.com/goalies","observedAt":"2026-12-03T16:00:00Z",
                            "data":{"goalieId":"g2","status":"EXPECTED","projectedPreferred":True}}],
                },
                "rosters":{
                    "TOR":{"sourceUrl":"https://api-web.nhle.com/v1/roster/TOR/current",
                           "observedAt":"2026-12-03T16:00:00Z","data":{"players":[
                               {"id":"11","name":"Scorer","position":"C","availability":"UNVERIFIED",
                                "deployment":{"sourceUrl":"https://dailyfaceoff.com/tor","observedAt":"2026-12-03T16:00:00Z",
                                              "data":{"EV":"F1","PP":1,"status":"PROJECTED"}}},
                               {"id":"12","name":"Injured","position":"L","availability":"INJURED"},
                               {"id":"13","name":"Goalie","position":"G","availability":"UNVERIFIED"},
                           ]}},
                    "MTL":{"sourceUrl":"https://api-web.nhle.com/v1/roster/MTL/current",
                           "observedAt":"2026-12-03T16:00:00Z","data":{"players":[
                               {"id":"21","name":"Defender","position":"D","availability":"PROJECTED_ACTIVE",
                                "deployment":{"sourceUrl":"https://dailyfaceoff.com/mtl","observedAt":"2026-12-03T16:00:00Z",
                                              "data":{"EV":"D1","PP":2,"status":"PROJECTED"}}},
                           ]}},
                },
            }],
        }
        capture={"date":DATE,"observed_at":"2026-12-03T17:00:00Z",
                 "official_schedule":[{"game_id":"33","date":DATE,"home_team":"MTL","away_team":"TOR",
                                       "start_utc":"2026-12-04T00:00:00Z","game_state":"FUT"}]}
        evidence=evidence_from_source_snapshot(snapshot,capture,"projected")
        game=evidence["games"][0]
        self.assertEqual(set(game["home_skater_ids"]),{"21"})
        self.assertEqual(set(game["away_skater_ids"]),{"11"})
        self.assertEqual(game["home_goalie"],"g2")
        self.assertEqual(game["away_goalie"],"g1")
        by_id={p["player_id"]:p for p in evidence["roster"]}
        self.assertEqual(by_id["11"]["projected_units"],["EV:F1","PP:PP1"])
        self.assertEqual(by_id["21"]["projected_units"],["EV:D1","PP:PP2"])
        self.assertNotIn("12",by_id)
        self.assertNotIn("13",by_id)

    def test_explicitly_nonpreferred_goalie_does_not_block_sole_neutral_projection(self):
        rows = [
            {"sourceUrl":"https://www.nhl.com/news/preview",
             "observedAt":"2026-12-03T16:00:00Z",
             "data":{"goalieId":"garand","status":"EXPECTED"}},
            {"sourceUrl":"https://daily.hockey/starting-goalies",
             "observedAt":"2026-12-03T16:30:00Z",
             "data":{"goalieId":"korpisalo","status":"EXPECTED","projectedPreferred":False}},
        ]
        chosen, matched = choose_projected_goalie(
            rows, instant(NOW), "2026-12-04T00:00:00Z")
        self.assertEqual(chosen, "garand")
        self.assertEqual({x["id"] for x in matched}, {"garand"})

    def test_multiple_neutral_goalie_projections_remain_unresolved(self):
        rows = [
            {"sourceUrl":"https://www.nhl.com/news/preview",
             "observedAt":"2026-12-03T16:00:00Z",
             "data":{"goalieId":"g1","status":"EXPECTED"}},
            {"sourceUrl":"https://www.betweenthelineshockey.com/tonight.md",
             "observedAt":"2026-12-03T16:30:00Z",
             "data":{"goalieId":"g2","status":"EXPECTED"}},
        ]
        chosen, _ = choose_projected_goalie(
            rows, instant(NOW), "2026-12-04T00:00:00Z")
        self.assertIsNone(chosen)

    def test_confirmed_goalie_overrides_conflicting_projected_preference(self):
        rows = [
            {"sourceUrl":"https://daily.hockey/starting-goalies",
             "observedAt":"2026-12-03T16:00:00Z",
             "data":{"goalieId":"g1","status":"EXPECTED","projectedPreferred":True}},
            {"sourceUrl":"https://www.nhl.com/news/preview",
             "observedAt":"2026-12-03T16:30:00Z",
             "data":{"goalieId":"g2","status":"CONFIRMED","projectedPreferred":False}},
        ]
        chosen, _ = choose_projected_goalie(
            rows, instant(NOW), "2026-12-04T00:00:00Z")
        self.assertEqual(chosen, "g2")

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
             "projected_unit":"EV:F1","projected_units":["EV:F1","PP:PP1"],
             "unit_source":"https://www.nhl.com/projected-lineups",
             "source":"https://www.nhl.com/projected-lineups",
             "published_at":"2026-12-03T16:00:00Z","unit_published_at":"2026-12-03T16:00:00Z",
             "mode":"projected","shoots":"left"},
            {"game_id":"33","team":"TOR","player_id":"13","player":"Assist",
             "projected_unit":"EV:F1","projected_units":["EV:F1","PP:PP1"],
             "unit_source":"https://www.nhl.com/projected-lineups",
             "source":"https://www.nhl.com/projected-lineups",
             "published_at":"2026-12-03T16:00:00Z","unit_published_at":"2026-12-03T16:00:00Z",
             "mode":"projected","shoots":"right"},
        ]
        plays,roles=derive_projected_route_inputs(ledger,roster)
        self.assertEqual(len(plays),2)
        self.assertEqual({p["unit"] for p in plays},{"EV:F1","PP:PP1"})
        self.assertTrue(all(p["not_current_role_confirmation"] for p in plays))
        self.assertEqual({(r["player_id"],r["role"],r["unit"]) for r in roles},
                         {("11","finisher","EV:F1"),("11","finisher","PP:PP1")})
        ledger["opportunities"]=plays
        ledger["deployments"]=roles
        routes=current_routes(ledger,roster,DATE)
        self.assertEqual(len(routes[("33","TOR","11")]),2)
        self.assertTrue(all(r["status"]=="projected_candidate"
                            for r in routes[("33","TOR","11")]))

    def test_handedness_uses_batch_bios_then_player_landing_for_missing_ids(self):
        roster = [
            {"player_id":"11","shoots":None,"source":"https://nhl.com/roster",
             "published_at":NOW},
            {"player_id":"12","shoots":None,"source":"https://nhl.com/roster",
             "published_at":NOW},
        ]
        goals = [{"shooterId":"11"}, {"shooterId":"13"}]
        calls = []
        def fake_fetch(url):
            calls.append(url)
            if "/skater/bios?" in url:
                return {"data":[{"playerId":11,"shootsCatches":"L"}]}
            if url.endswith("/player/12/landing"):
                return {"shootsCatches":"R"}
            if url.endswith("/player/13/landing"):
                return {"shootsCatches":"L"}
            raise ValueError("unexpected URL")
        coverage = collect_handedness(
            roster, goals, DATE, fetch=fake_fetch, observed_at=lambda:NOW, workers=2
        )
        by_id = {row["player_id"]:row for row in roster}
        self.assertEqual(by_id["11"]["shoots"], "L")
        self.assertIn("/skater/bios?", by_id["11"]["shoots_source"])
        self.assertEqual(by_id["12"]["shoots"], "R")
        self.assertTrue(by_id["12"]["shoots_source"].endswith("/player/12/landing"))
        self.assertEqual(goals[0]["shooterHandedness"], "L")
        self.assertEqual(goals[1]["shooterHandedness"], "L")
        self.assertTrue(goals[1]["shooterHandednessSource"].endswith("/player/13/landing"))
        self.assertEqual(coverage["matched_player_count"], 3)
        self.assertEqual(coverage["bios_matched_count"], 1)
        self.assertEqual(coverage["player_landing_fallback_count"], 2)
        self.assertEqual(coverage["missing_player_ids"], [])
        self.assertEqual(len(calls), 3)

    def test_projected_access_respects_credited_goal_strength_from_ledger(self):
        goal = {"type": "goal", "credited": True, "emptyNet": False,
                "gameId": "32", "eventId": "8", "date": "2026-12-01",
                "shooterId": "11", "goalieId": "12", "finishingAction": "one_timer",
                "goalieTarget": "blocker", "source": "https://www.nhl.com/recap",
                "published_at": "2026-12-03T16:30:00Z"}
        ledger = {
            "as_of": "2026-12-03T17:00:00Z", "slate": {"date": DATE},
            "games": [{"game_id": "33", "start_utc": "2026-12-04T00:00:00Z"}],
            "historicalOfficialPbpEvents": [goal],
            "permanent_player_profiles": {"verified_goal_event_ledger": [
                {**goal, "strength": "PP"}, {**goal, "goalieId": "99", "strength": "EV"},
            ]},
        }
        roster = [{"game_id": "33", "team": "TOR", "player_id": "11",
                   "projected_units": ["EV:F1", "PP:PP1", "PK:PK1"],
                   "source": "https://www.nhl.com/projected-lineups",
                   "published_at": "2026-12-03T16:00:00Z"}]
        plays, roles = derive_projected_route_inputs(ledger, roster)
        self.assertEqual([(r["unit"], r["historical_strength"]) for r in plays],
                         [("PP:PP1", "PP")])
        self.assertEqual([r["unit"] for r in roles], ["PP:PP1"])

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


class PublishedLedgerAdapterTest(unittest.TestCase):
    def test_goalie_weakness_category_flows_directly_from_public_card_into_g2(self):
        from unrestricted.ledger_handoff import archetype_decision, concession_styles
        as_of_text = "2026-12-16T12:00:00Z"
        as_of = instant(as_of_text)
        source = "https://www.nhl.com/gamecenter/2026020225"
        official = {
            "gameId":"2026020225", "eventId":"433", "shooterId":"1", "goalieId":"2",
            "date":"2026-11-01", "source":"https://api-web.nhle.com/v1/gamecenter/2026020225/play-by-play"
        }
        joined = dict(official)
        annotation = {
            **official, "shooterArchetype":"rebound_finisher",
            "source":source, "published_at":"2026-12-15T00:00:00Z"
        }
        document = {
            "as_of":"2026-12-15T18:00:00Z", "date":"2026-12-15",
            "official_season_coverage":{"season":"20262027"}, "coverage":{},
            "goalies":{"2":{
                "player_id":"2", "name":"Target Goalie", "position":"G",
                "official_goal_events":[official], "joined_goal_events":[joined],
                "scorer_annotations_against":[annotation]
            }},
            "skaters":{"1":{
                "player_id":"1", "name":"NYR Rebound Finisher", "position":"C",
                "official_goal_events":[official], "joined_goal_events":[joined],
                "scorer_archetype_annotations":[annotation]
            }}
        }
        permanent, saved = published_player_card_inputs(
            document, as_of_text, "2026-12-16"
        )
        goalie = permanent["goalies"]["2"]
        skater = permanent["skaters"]["1"]
        self.assertEqual(
            goalie["documented_concession_archetype_labels"], ["rebound_finisher"]
        )
        self.assertEqual(
            skater["documented_archetype_labels"], ["rebound_finisher"]
        )
        self.assertTrue(goalie["documented_concession_archetype_evidence"])
        # No reconstructed hand-position concession rows are supplied here:
        # the category already displayed on the public goalie card is enough.
        receipts = concession_styles(
            goalie, permanent, saved, "2", "high_slot", as_of
        )
        self.assertIn("rebound_finisher", {row["archetype"] for row in receipts})
        decision = archetype_decision(
            skater["documented_archetype_labels"], receipts
        )
        self.assertEqual(decision["decision"], "PASS")
        self.assertEqual(decision["matching_tags"], ["rebound_finisher"])


class LiveSlateFreezeTest(unittest.TestCase):
    def test_started_games_are_frozen_and_only_future_pregame_games_remain(self):
        capture = {
            "date": DATE, "observed_at": NOW,
            "official_schedule": [
                dict(GAME, game_state="FUT"),
                {"game_id":"34","date":DATE,"home_team":"A","away_team":"B",
                 "start_utc":"2026-12-03T16:00:00Z","game_state":"LIVE"},
                {"game_id":"35","date":DATE,"home_team":"C","away_team":"D",
                 "start_utc":"2026-12-04T01:00:00Z","game_state":"LIVE"},
                {"game_id":"36","date":DATE,"home_team":"E","away_team":"F",
                 "start_utc":"2026-12-04T02:00:00Z","game_state":"PRE"},
            ],
        }
        games = [{"game_id":gid} for gid in ("33","34","36")]
        roster = [{"game_id":gid,"player_id":gid} for gid in ("33","34","36")]
        filtered, future_games, future_roster = restrict_to_future_games(capture, games, roster, NOW)
        self.assertEqual(filtered["scheduled_game_ids"], ["33","36"])
        self.assertEqual(filtered["frozen_game_ids"], ["34","35"])
        self.assertEqual([row["game_id"] for row in filtered["official_schedule"]], ["33","36"])
        self.assertEqual([row["game_id"] for row in future_games], ["33","36"])
        self.assertEqual([row["game_id"] for row in future_roster], ["33","36"])
        self.assertEqual(filtered["observed_at"], NOW)
