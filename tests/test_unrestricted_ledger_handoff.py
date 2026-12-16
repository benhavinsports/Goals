from datetime import datetime, timezone
import json
from pathlib import Path
import unittest
from unrestricted.ledger_handoff import (
    archetype_decision, connect_goal_events, ledgers_by_id, profile_labels, target_archetypes,
    current, published_card_archetype_labels, enrich_official_goal_events, enrich_goal_creation_evidence,
)


class LedgerHandoff(unittest.TestCase):

    def test_freshness_cutoff_accepts_iso_string_and_aware_datetime(self):
        row = {"published_at":"2026-12-15T18:00:00Z"}
        self.assertTrue(current(row, "2026-12-16T12:00:00Z"))
        self.assertTrue(current(row, datetime(2026, 12, 16, 12, tzinfo=timezone.utc)))
        self.assertFalse(current(row, "2026-12-15T17:00:00Z"))
        self.assertFalse(current(row, datetime(2026, 12, 15, 17, tzinfo=timezone.utc)))

    def test_complementary_concession_copies_join_exact_identity(self):
        from unrestricted.ledger_handoff import concession_styles
        as_of = datetime(2026, 12, 16, 12, tzinfo=timezone.utc)
        identity = {"gameId":"2026020225", "eventId":"433", "shooterId":"1",
                    "goalieId":"2", "date":"2026-11-01",
                    "source":"https://www.nhl.com/game", "published_at":"2026-12-15T00:00:00Z"}
        lane = dict(identity, edgeArea="outside_r", edgeAreaSource=identity["source"])
        style = dict(identity, shooterArchetype="rebound_finisher",
                     shooterArchetypeSource=identity["source"])
        other = dict(style, shooterId="9", shooterArchetype="interior_receiver")
        ledger = {"as_of":"2026-12-15T00:00:00Z", "skaters":{"1":{"name":"Test"}},
                  "verified_goal_event_ledger":[lane,style,other]}
        rows = concession_styles({},ledger,{},"2","outside_r",as_of)
        self.assertEqual({r["archetype"] for r in rows},{"rebound_finisher"})

    def test_permanent_card_concession_reaches_lookup_and_official_join(self):
        from unrestricted.ledger_handoff import concession_styles
        cutoff = datetime(2026,12,16,12,tzinfo=timezone.utc)
        source = "https://www.nhl.com/game"
        row = {"game_id":"2026020225","event_id":"433","shooter_id":"1",
               "goalie_id":"2","date":"2026-11-01","source":source,
               "target_lane":"outside_r","finishing_action":"wrist"}
        ledger = {"as_of":"2026-12-15T00:00:00Z","skaters":{"1":{
            "documented_archetype_labels":["rebound_finisher"],"goal_events":[row]}}}
        receipts = concession_styles({},ledger,{},"2","outside_r",cutoff)
        self.assertEqual({r["archetype"] for r in receipts},{"rebound_finisher"})
        official = {"gameId":"2026020225","eventId":"433","shooterId":"1","goalieId":"2"}
        joined, = connect_goal_events([official],ledgers_by_id(ledger,{},cutoff))
        self.assertEqual(joined["edgeArea"],"outside_r")
        self.assertEqual(joined["finishingAction"],"wrist")

    def test_public_card_archetype_categories_are_consumed_for_both_sides_of_matchup(self):
        cutoff = datetime(2026, 12, 16, 12, tzinfo=timezone.utc)
        source = "https://www.nhl.com/game"
        official = {"gameId":"2026020225", "eventId":"433", "shooterId":"1", "goalieId":"2"}
        joined = dict(official)
        skater = {
            "player_id":"1", "official_goal_events":[official], "joined_goal_events":[joined],
            "scorer_archetype_annotations":[{
                **official, "shooterArchetype":"rebound_finisher",
                "source":source, "published_at":"2026-12-15T00:00:00Z"
            }]
        }
        goalie = {
            "player_id":"2", "official_goal_events":[official], "joined_goal_events":[joined],
            "scorer_annotations_against":[{
                **official, "shooterArchetype":"rebound_finisher",
                "source":source, "published_at":"2026-12-15T00:00:00Z"
            }]
        }
        self.assertEqual(
            published_card_archetype_labels(skater, "skaters", "20262027", cutoff),
            ["rebound_finisher"],
        )
        self.assertEqual(
            published_card_archetype_labels(goalie, "goalies", "20262027", cutoff),
            ["rebound_finisher"],
        )

    def test_public_card_archetype_category_respects_open_field_review(self):
        cutoff = datetime(2026, 12, 16, 12, tzinfo=timezone.utc)
        source = "https://www.nhl.com/game"
        official = {"gameId":"2026020225", "eventId":"433", "shooterId":"1", "goalieId":"2"}
        card = {
            "player_id":"1", "official_goal_events":[official],
            "joined_goal_events":[dict(official, field_reviews=[
                {"field":"shooterArchetype", "resolved":False}
            ])],
            "scorer_archetype_annotations":[{
                **official, "shooterArchetype":"rebound_finisher",
                "source":source, "published_at":"2026-12-15T00:00:00Z"
            }]
        }
        self.assertEqual(
            published_card_archetype_labels(card, "skaters", "20262027", cutoff), []
        )

    def test_goalie_card_scorer_annotations_against_feed_concession_lookup(self):
        from unrestricted.ledger_handoff import concession_styles
        cutoff = datetime(2026, 12, 16, 12, tzinfo=timezone.utc)
        source = "https://www.nhl.com/game"
        profile = {
            "hand_position_concession_events":[{
                "gameId":"2026020225", "eventId":"433", "goalie_id":"2",
                "shooter_id":"1", "date":"2026-11-01", "target_lane":"high_slot",
                "source":source
            }],
            "scorer_annotations_against":[{
                "gameId":"2026020225", "eventId":"433", "shooterId":"1", "goalieId":"2",
                "shooterArchetype":"rebound_finisher", "source":source,
                "published_at":"2026-12-15T00:00:00Z"
            }]
        }
        rows = concession_styles(profile, {"as_of":"2026-12-15T00:00:00Z"}, {},
                                 "2", "high_slot", cutoff)
        self.assertEqual([row["archetype"] for row in rows], ["rebound_finisher"])

    def test_goalie_wide_weakness_category_is_not_hidden_by_an_exact_lane_category(self):
        result = archetype_decision(["rebound_finisher"], [
            {"lane_status":"EXACT", "archetype":"interior_receiver"},
            {"lane_status":"GOALIE_PROFILE", "archetype":"rebound_finisher"},
        ])
        self.assertEqual(result["decision"], "PASS")
        self.assertEqual(result["matching_tags"], ["rebound_finisher"])
        self.assertEqual(
            result["archetype_match_scope"],
            "EXACT_TARGET_LANE_AND_GOALIE_CONCESSION_PROFILE",
        )

    def test_tags_do_not_require_scorer_goal_in_target_area(self):
        target = [{"archetype":"rebound_finisher"}]
        for known in (["rebound_finisher"], ["other", "rebound_finisher"]):
            self.assertEqual(archetype_decision(known, target)["decision"], "PASS")
        self.assertEqual(archetype_decision(["interior_receiver"], target)["decision"], "ELIMINATED")
        self.assertEqual(archetype_decision([], target)["decision"], "PENDING")
        self.assertEqual(archetype_decision(["rebound_finisher"], [])["decision"], "PENDING")
        self.assertEqual(archetype_decision(["interior_receiver"], [
            {"lane_status":"PENDING","archetype":"rebound_finisher"}
        ])["decision"], "PENDING")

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

    def test_permanent_snake_case_event_ids_join_to_official_goal(self):
        cutoff = datetime(2026, 12, 13, 16, 50, tzinfo=timezone.utc)
        goal = {"gameId":"2026020225","eventId":"433","shooterId":"8481581","goalieId":"8482982"}
        saved = {"game_id":"2026020225","event_id":"433","shooter_id":"8481581","goalie_id":"8482982",
                 "published_at":"2026-12-13T16:40:00Z","source":"https://www.nhl.com/game",
                 "shooter_archetype":"rebound_finisher","shooter_archetype_source":"https://www.nhl.com/game",
                 "edge_area":"outside_l","edge_area_source":"https://www.nhl.com/game"}
        index = ledgers_by_id({"verified_goal_event_ledger":[saved]}, {}, cutoff)
        joined, = connect_goal_events([goal], index)
        self.assertEqual(joined["shooterArchetype"],"rebound_finisher")
        self.assertEqual(joined["edgeArea"],"outside_l")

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

    def test_event_annotation_connects_scorer_profile_and_exact_g0_lane(self):
        from unrestricted.ledger_handoff import concession_styles
        as_of = datetime(2026, 12, 13, 16, 50, tzinfo=timezone.utc)
        profile = {"hand_position_concession_events": [{
            "gameId":"2026020225","eventId":"433","goalie_id":"8482982",
            "shooter_id":"8481581","date":"2026-10-31","target_lane":"outside_l",
            "source":"https://www.nhl.com/scores/htmlreports/20262027/GS020225.HTM"
        }]}
        ledger = {
            "as_of":"2026-12-13T16:40:00Z",
            "skaters":{"8481581":{"name":"Thomas Harley","documented_archetype_labels":[]}},
            "scorer_archetype_annotations":[{
                "gameId":"2026020225","eventId":"433","shooterId":"8481581",
                "goalieId":"8482982","shooterArchetype":"rebound_finisher",
                "source":"https://www.edgehalla.com/nhl/goals/replay/2026020225-433-thomas-harley",
                "published_at":"2026-12-13T16:40:00Z"
            }]
        }
        rows = concession_styles(profile, ledger, {}, "8482982", "outside_l", as_of)
        self.assertEqual(len(rows),1)
        self.assertEqual(rows[0]["archetype"],"rebound_finisher")
        self.assertEqual(rows[0]["lane_status"],"EXACT")
        self.assertEqual(rows[0]["scorer_profile_receipt"]["name"],"Thomas Harley")
        self.assertEqual(rows[0]["scorer_profile_receipt"]["profile_link_status"],"LINKED")

    def test_approximate_provider_lane_is_pending_and_cannot_define_target_archetype(self):
        from unrestricted.ledger_handoff import concession_styles
        as_of = datetime(2026, 12, 13, 16, 50, tzinfo=timezone.utc)
        profile = {"hand_position_concession_events":[{
            "gameId":"2026020339","eventId":"254","goalie_id":"8476412",
            "shooter_id":"8473986","date":"2026-11-17","edgeArea":"l_circle",
            "edgeAreaSource":"https://www.nhl.com/news/anaheim-ducks-st-louis-blues-game-recap-november-17-2026",
            "providerOriginZone":"low_slot","providerOriginApproximate":True,
            "source":"https://www.nhl.com/news/anaheim-ducks-st-louis-blues-game-recap-november-17-2026"
        }]}
        ledger = {"as_of":"2026-12-13T16:40:00Z","skaters":{"8473986":{
            "name":"Alex Killorn","documented_archetype_labels":["rebound_finisher"]}}}
        rows = concession_styles(profile,ledger,{},"8476412","low_slot",as_of)
        self.assertEqual(len(rows),1)
        self.assertEqual(rows[0]["lane_status"],"PENDING")
        self.assertEqual(rows[0]["archetype"],"rebound_finisher")
        self.assertEqual(archetype_decision(["rebound_finisher"],rows)["decision"],"PENDING")

    def test_unannotated_exact_concession_is_visible_pending_not_silently_dropped(self):
        from unrestricted.ledger_handoff import concession_styles
        as_of = datetime(2026, 12, 13, 16, 50, tzinfo=timezone.utc)
        profile = {"hand_position_concession_events":[{
            "gameId":"2026020299","eventId":"631","goalie_id":"8480022",
            "shooter_id":"8476479","date":"2026-11-12","target_lane":"r_circle",
            "source":"https://www.nhl.com/news/montreal-canadiens-boston-bruins-game-recap-november-12-2026"
        }]}
        ledger = {"as_of":"2026-12-13T16:40:00Z","skaters":{"8476479":{
            "name":"Phillip Danault","documented_archetype_labels":[]}}}
        rows = concession_styles(profile,ledger,{},"8480022","r_circle",as_of)
        self.assertEqual(len(rows),1)
        self.assertEqual(rows[0]["lane_status"],"EXACT")
        self.assertEqual(rows[0]["decision"],"PENDING")
        self.assertIsNone(rows[0]["archetype"])
        self.assertEqual(rows[0]["scorer_profile_receipt"]["name"],"Phillip Danault")
        self.assertEqual(archetype_decision(["interior_receiver"],rows)["decision"],"PENDING")

    def test_previous_season_concessions_do_not_define_current_season_g2(self):
        from unrestricted.ledger_handoff import concession_styles
        as_of = datetime(2026, 12, 13, 16, 50, tzinfo=timezone.utc)
        profile = {"hand_position_concession_events":[{
            "gameId":"2025020750","eventId":"772","goalie_id":"8475683",
            "shooter_id":"8482100","date":"2026-01-16","target_lane":"r_point",
            "source":"https://www.nhl.com/news/florida-panthers-carolina-hurricanes-game-recap-january-16-2026"
        }]}
        ledger = {"as_of":"2026-12-13T16:40:00Z","skaters":{"8482100":{
            "name":"Alexander Nikishin","documented_archetype_labels":["interior_receiver"]}}}
        self.assertEqual(concession_styles(profile,ledger,{},"8475683","r_point",as_of),[])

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
        g2_by_id = {p["player_id"]: p for p in out["G2"]["records"]}
        self.assertEqual(g2_by_id["p2"]["edge_profile_status"], "AVAILABLE")
        self.assertEqual(g2_by_id["p2"]["shooter_archetype"]["edge_goal_origin_profile"]["selected_lane_own_goal_count"], 4)
        self.assertEqual(g2_by_id["p0"]["edge_profile_status"], "MISSING_PENDING")
        self.assertEqual(out["G3"]["records"][0]["hand_position_bucket"], "L-F")
        self.assertTrue(out["G3"]["records"][0]["advanced"])


    def test_official_clip_ledger_evidence_is_joined_by_exact_credited_goal_identity(self):
        root = Path(__file__).resolve().parents[1]
        bundle = json.loads((root / "data" / "ledger-goal-clip-evidence-2026-27.json").read_text())
        annotation = next(row for row in bundle["annotations"] if row.get("finishingAction"))
        pbp = f"https://api-web.nhle.com/v1/gamecenter/{annotation['gameId']}/play-by-play"
        event = {
            "gameId": annotation["gameId"], "eventId": annotation["eventId"],
            "shooterId": annotation["shooterId"], "goalieId": annotation["goalieId"],
            "emptyNet": False, "highlight_url": annotation["source"],
            "source": pbp, "official_source": pbp,
        }
        cutoff = datetime.fromisoformat(bundle["observed_at"])
        joined, coverage = enrich_official_goal_events([event], cutoff, root=root)
        self.assertEqual(joined[0]["finishingAction"], annotation["finishingAction"])
        self.assertEqual(joined[0]["ledger_evidence_sources"]["finishingAction"], annotation["source"])
        self.assertEqual(coverage["clip_event_matches"], 1)
        self.assertGreater(coverage["clip_fields_applied"], 0)

    def test_reviewed_snapshot_ledger_evidence_is_joined_to_matching_official_pbp(self):
        root = Path(__file__).resolve().parents[1]
        bundle = json.loads((root / "data" / "ledger-reviewed-snapshot-evidence-2026-12-14.json").read_text())
        review, field, receipt = next(
            (row, field, receipt)
            for row in bundle["events"]
            for field, receipt in row["fields"].items()
            if receipt.get("type") == "official_recap"
        )
        pbp = f"https://api-web.nhle.com/v1/gamecenter/{review['gameId']}/play-by-play"
        event = {
            "gameId": review["gameId"], "eventId": review["eventId"],
            "shooterId": review["shooterId"], "goalieId": review["goalieId"],
            "date": review["date"], "period": review["period"],
            "time_in_period": review["timeInPeriod"],
            "officialShotType": review["officialShotType"], "emptyNet": False,
            "source": pbp, "official_source": pbp,
        }
        cutoff = datetime.fromisoformat(bundle["snapshot_as_of"])
        joined, coverage = enrich_official_goal_events([event], cutoff, root=root)
        self.assertEqual(joined[0][field], receipt["value"])
        self.assertEqual(joined[0]["ledger_evidence_sources"][field], receipt["source"])
        self.assertEqual(coverage["snapshot_review_event_matches"], 1)
        self.assertGreater(coverage["snapshot_review_fields_applied"], 0)


    def test_official_nhl_video_creation_evidence_joins_exact_unassisted_goal(self):
        root = Path(__file__).resolve().parents[1]
        bundle = json.loads((root / "data" / "ledger-goal-creation-evidence-2025-26.json").read_text())
        annotation = bundle["annotations"][0]
        pbp = f"https://api-web.nhle.com/v1/gamecenter/{annotation['gameId']}/play-by-play"
        event = {
            "type": "goal", "credited": True,
            "gameId": annotation["gameId"], "eventId": annotation["eventId"],
            "shooterId": annotation["shooterId"], "goalieId": annotation["goalieId"],
            "date": annotation["date"], "emptyNet": False,
            "source": pbp, "published_at": bundle["observed_at"],
            "assistIds": [],
        }
        cutoff = datetime.fromisoformat(bundle["snapshot_as_of"])
        joined, coverage = enrich_goal_creation_evidence([event], cutoff, root=root)
        self.assertTrue(joined[0]["selfCreated"])
        self.assertEqual(joined[0]["creatorIds"], [annotation["shooterId"]])
        self.assertEqual(joined[0]["selfCreatedSource"], annotation["source"])
        self.assertEqual(coverage["exact_event_matches"], 1)
        self.assertEqual(coverage["unmatched_annotations"], [])

        wrong_shooter = dict(event, shooterId="8480000")
        unmatched, mismatch_coverage = enrich_goal_creation_evidence(
            [wrong_shooter], cutoff, root=root
        )
        self.assertNotIn("selfCreated", unmatched[0])
        self.assertEqual(mismatch_coverage["exact_event_matches"], 0)
        self.assertEqual(len(mismatch_coverage["unmatched_annotations"]), 1)

        earlier_cutoff = datetime(2026, 12, 14, 23, 59, tzinfo=timezone.utc)
        historical, historical_coverage = enrich_goal_creation_evidence(
            [event], earlier_cutoff, root=root
        )
        self.assertNotIn("selfCreated", historical[0])
        self.assertEqual(historical_coverage["status"], "NOT_YET_AVAILABLE_AS_OF_RUN")
