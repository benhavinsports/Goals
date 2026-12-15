import copy
import json
import unittest
from scripts.audit_public_ledger import audit
from nhl_true_blender_engine.player_ledger_official import record_roster_history, finalize_roster_history, extract_game_usage
from nhl_true_blender_engine.player_ledger import archived_identity_receipts, edge_recovery_status
from nhl_true_blender_engine.player_ledger_conflicts import attach as attach_field_reviews, index as index_field_reviews


class PublicLedgerAuditTest(unittest.TestCase):
    def fixture(self):
        event = {"gameId": "2026020045", "eventId": 112, "shooterId": "700", "goalieId": "801",
                 "emptyNet": False, "period": 1, "timeInPeriod": "04:27",
                 "source": "https://api-web.nhle.com/v1/gamecenter/2026020045/play-by-play"}
        combined = event | {"shooterId": 700, "goalieId": 801, "finishingAction": "snap"}
        def profile(pid, label):
            return {"player_id": pid, "name": label, "name_source": "permanent_profile", "active_season_profile": True,
                    "official_goal_events": [copy.deepcopy(event)], "joined_goal_events": [copy.deepcopy(combined)]}
        return {"generated_at": "2026-12-14T22:00:00Z", "official_season_coverage": {"season": "20262027", "credited_goals": 1},
                "source_inventory": {}, "goalies": {"801": profile("801", "Goalie")},
                "skaters": {"700": profile("700", "Skater")}}

    def test_audit_is_deterministic_and_separates_values_from_receipts(self):
        d = self.fixture()
        a = audit(d)
        self.assertEqual(json.dumps(a, sort_keys=True), json.dumps(audit(d), sort_keys=True))
        self.assertEqual(a["technical_integrity"], "pass")
        self.assertEqual(a["event_field_states"]["finishingAction"], {"present_without_field_receipt": 1})
        self.assertEqual(a["event_field_states"]["goalieTarget"], {"unverified": 1})
        self.assertEqual(len(a["profile_rows"]), 2)

    def test_mirror_and_owner_conflicts_fail(self):
        d = self.fixture()
        d["goalies"]["801"]["joined_goal_events"][0]["finishingAction"] = "backhand"
        d["goalies"]["801"]["joined_goal_events"][0]["goalieId"] = 999
        errors = {x["problem"] for x in audit(d)["failures"]}
        self.assertTrue({"annotation_mirror", "event_owner_or_duplicate", "official_goalie_mirror_mismatch"} <= errors)

    def test_disputes_remain_explicit_and_are_attached_to_both_player_mirrors(self):
        row = {
            "event_id": "nhl:game:2026020045:event:112",
            "scorer": "nhl:player:700", "goalie": "nhl:player:801",
            "field": "finishingAction", "status": "source_conflict",
            "source_variants": {
                "snap": ["https://www.nhl.com/video/example-6400000000001"],
                "wrist": ["https://www.nhl.com/news/example-recap"],
            },
            "note": "The event-linked clip and dated recap use different release labels.",
            "review": {},
        }
        conflict = {
            "register_id": "frozen-test", "scope": "frozen",
            "coverage": {"disputes_reviewed": 1, "disputes_remaining": 1},
            "results": [row],
        }
        d = self.fixture()
        review_index, _ = index_field_reviews(conflict)
        for group in ("skaters", "goalies"):
            for card in d[group].values():
                for view in ("official_goal_events", "joined_goal_events"):
                    attach_field_reviews(card[view][0], review_index)
        a = audit(d, conflict)
        self.assertEqual(a["event_field_states"]["finishingAction"], {"conflicting": 1})
        self.assertEqual(a["open_conflict_fields_in_frozen_review"], 1)
        self.assertEqual(a["open_conflict_fields_in_live_review"], 0)
        self.assertEqual(a["open_conflict_fields_total"], 1)
        self.assertEqual(a["field_review_summary"]["open"], 1)
        self.assertEqual(a["event_rows"][0]["field_conflicts"][0]["field"], "finishingAction")
        self.assertEqual(a["event_rows"][0]["field_reviews"][0]["source_variants"], row["source_variants"])
        self.assertEqual(a["technical_integrity"], "pass")

    def test_live_conflicts_are_counted_separately_from_frozen_reviews(self):
        frozen = {
            "register_id": "frozen-2026-12-14", "scope": "frozen",
            "coverage": {"disputes_reviewed": 1, "disputes_remaining": 1},
            "results": [{
                "event_id": "nhl:game:2026020045:event:112",
                "scorer": "nhl:player:700", "goalie": "nhl:player:801",
                "field": "finishingAction", "status": "source_conflict",
                "source_variants": {"snap": ["https://www.nhl.com/video/example-6400000000001"]},
                "note": "Frozen conflict.", "review": {},
            }],
        }
        live = {
            "register_id": "live-2026-12-15", "scope": "live",
            "snapshot_as_of": "2026-12-15T09:38:00Z",
            "coverage": {"disputes_reviewed": 1, "disputes_remaining": 1},
            "results": [{
                "event_id": "nhl:game:2026020045:event:112",
                "scorer": "nhl:player:700", "goalie": "nhl:player:801",
                "field": "goalieTarget", "status": "source_conflict",
                "source_variants": {"blocker_side": ["https://www.reuters.com/sports/example"]},
                "note": "Live conflict.", "review": {},
            }],
        }
        disputes = {"registers": [frozen, live]}
        d = self.fixture()
        review_index, _ = index_field_reviews(disputes)
        for group in ("skaters", "goalies"):
            for card in d[group].values():
                for view in ("official_goal_events", "joined_goal_events"):
                    attach_field_reviews(card[view][0], review_index)
        result = audit(d, disputes)
        self.assertEqual(result["open_conflict_fields_in_frozen_review"], 1)
        self.assertEqual(result["open_conflict_fields_in_live_review"], 1)
        self.assertEqual(result["open_conflict_fields_total"], 2)
        self.assertEqual(result["field_review_summary"]["by_scope"]["frozen"]["open"], 1)
        self.assertEqual(result["field_review_summary"]["by_scope"]["live"]["open"], 1)
        self.assertEqual(len(result["event_rows"][0]["field_reviews"]), 2)
        self.assertEqual(result["technical_integrity"], "pass")

    def test_conflict_review_for_wrong_scorer_id_fails_exact_event_identity_audit(self):
        conflict = {
            "register_id": "frozen-test", "scope": "frozen",
            "coverage": {"disputes_reviewed": 1, "disputes_remaining": 1},
            "results": [{
                "event_id": "nhl:game:2026020045:event:112",
                "scorer": "nhl:player:999", "goalie": "nhl:player:801",
                "field": "finishingAction", "status": "source_conflict",
                "source_variants": {"snap": ["https://www.nhl.com/video/example-6400000000001"]},
                "note": "Wrong scorer ID must not attach.", "review": {},
            }],
        }
        result = audit(self.fixture(), conflict)
        self.assertIn("field_review_official_event_identity_mismatch", {x["problem"] for x in result["failures"]})
        self.assertEqual(result["technical_integrity"], "fail")

    def test_actual_boxscore_usage_does_not_invent_line_assignments(self):
        game = {"game_id": "2026020001", "date": "2026-10-06", "away_team": "AAA", "home_team": "BBB"}
        box = {"id": 2026020001, "gameDate": game["date"], "gameState": "OFF",
               "awayTeam": {"abbrev": "AAA"}, "homeTeam": {"abbrev": "BBB"},
               "playerByGameStats": {"awayTeam": {"forwards": [{"playerId": 700, "position": "C", "toi": "14:22", "shifts": 18}]},
                                     "homeTeam": {"goalies": [{"playerId": 801, "position": "G", "starter": True, "toi": "60:00"},
                                                               {"playerId": 802, "position": "G", "starter": False, "toi": "00:00"}]}}}
        rows = extract_game_usage(box, game, "2026-10-07T00:00:00Z")
        self.assertEqual(rows["700"]["shifts"], 18)
        self.assertNotIn("projected_units", rows["700"])
        self.assertTrue(rows["801"]["starter"])
        self.assertFalse(rows["802"]["starter"])
        self.assertNotIn("starter", rows["700"])
        with self.assertRaises(ValueError):
            extract_game_usage(dict(box, id=2026020002), game, "2026-10-07T00:00:00Z")
        d = self.fixture()
        d["skaters"]["700"]["official_game_usage"] = [rows["700"]]
        d["goalies"]["801"]["official_game_usage"] = [rows["801"]]
        fields = {r["role"]: r["fields"] for r in audit(d)["profile_rows"]}
        self.assertEqual(fields["goalies"]["goalie_start"]["state"], "source_backed")
        self.assertEqual(fields["skaters"]["actual_game_usage"]["state"], "source_backed")

        backup_only = self.fixture()
        backup_only["goalies"]["801"]["official_game_usage"] = [rows["802"]]
        backup_fields = {r["role"]: r["fields"] for r in audit(backup_only)["profile_rows"]}
        self.assertEqual(backup_fields["goalies"]["actual_game_usage"]["state"], "source_backed")
        self.assertEqual(backup_fields["goalies"]["goalie_start"]["state"], "unverified")
        self.assertEqual(fields["skaters"]["lineup"]["state"], "unverified")
        self.assertEqual(fields["skaters"]["deployment"]["state"], "unverified")

    def test_official_roster_history_tracks_distinct_teams_positions_and_exact_games(self):
        history = {}
        record_roster_history(history, {"game_id": "2026020001", "date": "2026-10-06"},
                              {"700": {"team": "AAA", "positionCode": "C"}})
        record_roster_history(history, {"game_id": "2026020002", "date": "2026-10-07"},
                              {"700": {"team": "BBB", "positionCode": "R"}, "801": {"team": "BBB", "positionCode": "G"}})
        record_roster_history(history, {"game_id": "2026020002", "date": "2026-10-07"},
                              {"700": {"team": "BBB", "positionCode": "R"}, "801": {"team": "BBB", "positionCode": "G"}})
        rows = finalize_roster_history(history)
        self.assertEqual([(x["team"], x["position"]) for x in rows["700"]], [("AAA", "C"), ("BBB", "R")])
        self.assertEqual(rows["700"][1]["roster_listings"], 1)
        self.assertEqual(rows["700"][1]["game_ids"], ["2026020002"])
        self.assertEqual(rows["700"][1]["source"], "https://api-web.nhle.com/v1/gamecenter/2026020002/play-by-play")
        d = self.fixture()
        d["skaters"]["700"]["official_roster_history"] = rows["700"]
        d["goalies"]["801"]["official_roster_history"] = rows["801"]
        for card in audit(d)["profile_rows"]:
            for field in ("team_history", "position_history"):
                self.assertEqual(card["fields"][field]["state"], "source_backed")
                self.assertEqual(card["fields"][field]["observed_at"], "2026-10-07")
            self.assertEqual(card["fields"]["aliases"]["state"], "unverified")

    def test_dated_roster_deployment_and_goalie_start_are_source_backed(self):
        d = self.fixture()
        d["skaters"]["700"]["lineup_observations"] = [{
            "source": "https://www.rotowire.com/hockey/nhl-lineups.php",
            "published_at": "2026-12-14T01:00:00Z",
        }]
        d["skaters"]["700"]["deployment_observations"] = [{
            "source": "https://www.rotowire.com/daily/nhl/nhl_adv_lineups.php",
            "published_at": "2026-12-14T01:00:00Z",
            "not_current_role_confirmation": True,
        }]
        d["goalies"]["801"]["goalie_start_observations"] = [{
            "source": "https://www.rotowire.com/hockey/nhl-lineups.php",
            "published_at": "2026-12-14T01:00:00Z",
            "goalie_status": "CONFIRMED",
        }]
        rows = {(row["role"], row["player_id"]): row for row in audit(d)["profile_rows"]}
        skater = rows[("skaters", "700")]["fields"]
        goalie = rows[("goalies", "801")]["fields"]
        self.assertEqual(skater["lineup"]["state"], "source_backed")
        self.assertEqual(skater["deployment"]["state"], "source_backed")
        self.assertEqual(goalie["goalie_start"]["state"], "source_backed")

    def test_inactive_players_do_not_count_current_season_fields_as_missing(self):
        d = self.fixture()
        for group in ("skaters", "goalies"):
            for card in d[group].values():
                card["active_season_profile"] = False
        rows = {(row["role"], row["player_id"]): row for row in audit(d)["profile_rows"]}
        skater = rows[("skaters", "700")]["fields"]
        goalie = rows[("goalies", "801")]["fields"]
        for field in ("current_team", "season_teams", "edge_zones", "moneypuck_splits", "lineup", "deployment"):
            self.assertEqual(skater[field]["state"], "not_applicable")
        self.assertEqual(skater["goalie_start"]["state"], "not_applicable")
        self.assertEqual(goalie["goalie_start"]["state"], "not_applicable")

    def test_no_shot_sample_is_dated_and_does_not_invent_zones(self):
        receipt = {"source": "https://api-web.nhle.com/v1/player/700/landing",
                   "retrieved_at": "2026-12-15T08:55:00Z",
                   "verifiedRegularSeasonShotSample": {"season": "20262027", "games": 2, "shots_on_goal": 0}}
        collector = {"source": "https://api-web.nhle.com/v1/edge/skater-shot-location-detail/{playerId}/20262027/2",
                     "failed": {"700": "404"}}
        status = edge_recovery_status("700", {}, collector, receipt, "2026-12-15")
        self.assertEqual(status["status"], "NO_SHOTS_ON_GOAL_IN_VERIFIED_SAMPLE")
        self.assertEqual(edge_recovery_status("700", {}, collector, receipt, "2026-12-16")["status"],
                         "UNAVAILABLE_PENDING_VERIFICATION")
        snapshot = self.fixture()
        snapshot["skaters"]["700"]["edge_recovery_status"] = status
        rows = {row["role"]: row["fields"] for row in audit(snapshot)["profile_rows"]}
        self.assertEqual(rows["skaters"]["edge_zones"]["state"], "not_applicable")
        self.assertEqual(rows["skaters"]["edge_zones"]["source"], receipt["source"])
        self.assertIsNone(rows["skaters"]["edge_zones"]["value"])
        self.assertEqual(rows["goalies"]["lineup"]["state"], "not_applicable")
        self.assertEqual(rows["goalies"]["deployment"]["state"], "not_applicable")
        self.assertEqual(rows["goalies"]["goalie_start"]["state"], "unverified")

    def test_archive_only_accepts_exact_official_player_path(self):
        record = {"playerId": "123", "positionCode": "G", "shootsCatches": "L",
                  "source": "https://api-web.nhle.com/v1/player/123/landing", "raw_sha256": "a" * 64}
        other = record | {"playerId": "124"}
        self.assertEqual(archived_identity_receipts({"records": [record, other]}), {"123": record})

    def test_goalie_can_legitimately_have_a_scoring_card(self):
        d = self.fixture()
        card = d["skaters"].pop("700")
        card.update(player_id="801", position="G")
        d["skaters"]["801"] = card
        for r in (card, d["goalies"]["801"]):
            for f in ("official_goal_events", "joined_goal_events"):
                r[f][0]["shooterId"] = "801"
        result = audit(d)
        self.assertEqual(result["technical_integrity"], "pass")
        self.assertEqual(result["goalies_with_credited_scoring_cards"], ["801"])
        self.assertEqual(result["distinct_nhl_player_ids"], 1)
