import unittest

from nhl_true_blender_engine.player_ledger_recaps import (
    CREDITED_TOUCH_CORRECTIONS, GAME_0506_LEGACY_RECAP, GAME_0506_RECAP, collect, enrich,
)
from nhl_true_blender_engine.player_ledger import build
import hashlib


class PlayerLedgerRecapsTest(unittest.TestCase):
    event = {"gameId":"2026020001","eventId":15,"shooterId":"10","goalieId":"20",
             "shooterName":"Test van Player","shooterLastName":"van Player", "period":2,"timeInPeriod":"05:11"}
    recap = {**event,"source":"https://www.nhl.com/recap", "goalieTarget":"five_hole",
             "finishingAction":"backhand","shooterArchetype":"rebound_finisher"}

    def test_season_bridge_requires_exact_event_id_and_retains_curated_value(self):
        def collector(games, rows, workers):
            self.assertEqual(rows[0]["scorer_last_name"], "van Player")
            self.assertEqual(rows[0]["time_in_period"], "05:11")
            return [self.recap], []
        annotations, coverage = collect({"games":[{}],"skaters":{"10":[self.event]}}, collector=collector)
        self.assertEqual(coverage["games_reviewed"], 1)
        matched = enrich({**self.event}, annotations)
        self.assertEqual(matched["goalieTarget"], "five_hole")
        self.assertEqual(matched["ledgerTargetSource"], self.recap["source"])
        self.assertNotIn("goalieTarget", enrich({**self.event,"goalieId":"21"}, annotations))
        disputed = enrich({**self.event,"goalieTarget":"glove_side"},annotations)
        self.assertEqual(disputed["goalieTarget"], "glove_side")
        self.assertNotIn("finishingAction", disputed)


    def test_reviewed_clip_source_is_kept_when_recap_has_other_fields(self):
        row = {"gameId":"2026020377","eventId":720,"shooterId":"8478498","goalieId":"8482123",
               "shooterName":"Jake DeBrusk","period":2,"timeInPeriod":"16:56",
               "date":"2026-11-22","emptyNet":False}
        recap = {**row,"shooterArchetype":"rebound_finisher","source":"https://www.nhl.com/news/example"}
        annotations, _ = collect({"games":[{}], "skaters":{"8478498":[row]}},
                                 collector=lambda *a, **k: ([recap], []))
        result = enrich(dict(row), annotations)
        self.assertEqual(result["finishingAction"], "put_back")
        self.assertIn("/video/chi-van-debrusk-", result["ledgerFinishSource"])
        self.assertEqual(result["shooterArchetypeSource"], recap["source"])
        self.assertNotIn("goalieTarget", result)


    def test_chytil_credited_goal_is_tagged_as_greenway_skate_deflection(self):
        recap = "https://www.nhl.com/news/chicago-blackhawks-vancouver-canucks-game-recap-november-22-2026"
        excerpt = "his cross-ice pass on a 2-on-1 rush bounced in off the skate of a backchecking Greenway."
        excerpt_hash = "32a03deeb699f69434e912b40f8153f8f601616eec7daefa6444b5d2f917ee2a"
        self.assertEqual(hashlib.sha256(excerpt.encode("utf-8")).hexdigest(), excerpt_hash)
        row = {
            "gameId": "2026020377", "eventId": 152, "shooterId": "8480078", "goalieId": "8482123",
            "shooterName": "Filip Chytil", "shooterLastName": "Chytil",
            "date": "2026-11-22", "period": 2, "timeInPeriod": "06:39",
            "officialShotType": "wrist", "emptyNet": False,
            "source": "https://api-web.nhle.com/v1/gamecenter/2026020377/play-by-play",
            "official_source": "https://api-web.nhle.com/v1/gamecenter/2026020377/play-by-play",
            "clip": "https://nhl.com/video/chi-van-chytil-scores-goal-against-drew-commesso-6408748850112",
        }
        annotations, _ = collect(
            {"games": [], "skaters": {"8480078": [row]}},
            collector=lambda *args, **kwargs: ([], []),
        )
        got = enrich(dict(row), annotations)
        self.assertEqual(got["finishingAction"], "deflection")
        self.assertEqual(got["ledgerFinishSource"], recap)
        self.assertEqual(got["ledgerFinishSourceExcerpt"], excerpt)
        self.assertEqual(got["ledgerFinishSourceExcerptSha256"], excerpt_hash)
        self.assertNotIn("goalieTarget", got)

    def test_batherson_misleading_clip_slug_is_replaced_with_credited_scorer_replay(self):
        old_clip = "https://nhl.com/video/nsh-ott-pinto-scores-goal-against-matt-murray-6406627326112"
        correct_clip = "https://www.nhl.com/video/topic/highlights/nsh-ott-batherson-scores-goal-against-matt-murray-6406629011112"
        recap = "https://www.nhl.com/news/nashville-predators-ottawa-senators-game-recap-october-10-2026"
        excerpt = "Batherson tied it 2-2 by tipping a shot from Shane Pinto past Matt Murray."
        excerpt_hash = "8b08c921bad484fd174aa3d7c6e0fb3c4a0f38c9c3f71a5499a25848182a5e8a"
        self.assertEqual(hashlib.sha256(excerpt.encode("utf-8")).hexdigest(), excerpt_hash)
        row = {
            "gameId": "2026020076", "eventId": 1091, "shooterId": "8480208", "goalieId": "8483575",
            "shooterName": "Drake Batherson", "shooterLastName": "Batherson",
            "date": "2026-10-10", "period": 3, "timeInPeriod": "18:37",
            "officialShotType": "deflected", "emptyNet": False,
            "source": "https://api-web.nhle.com/v1/gamecenter/2026020076/play-by-play",
            "official_source": "https://api-web.nhle.com/v1/gamecenter/2026020076/play-by-play",
            "clip": old_clip, "finishingAction": "deflection", "ledgerFinishSource": old_clip,
        }
        annotations, _ = collect(
            {"games": [], "skaters": {"8480208": [row]}},
            collector=lambda *args, **kwargs: ([], []),
        )
        got = enrich(dict(row), annotations)
        self.assertEqual(got["clip"], correct_clip)
        self.assertEqual(got["ledgerFinishSource"], recap)
        self.assertEqual(got["finishingAction"], "deflection")
        self.assertEqual(got["ledgerRejectedClip"]["source"], old_clip)
        self.assertIn("shows this same 18:37 tying goal", got["ledgerRejectedClip"]["reason"])
        self.assertEqual(got["ledgerRejectedFinishSource"]["source"], old_clip)
        self.assertEqual(got["ledgerFinishSourceExcerpt"], excerpt)
        self.assertEqual(got["ledgerFinishSourceExcerptSha256"], excerpt_hash)
        self.assertEqual(got["ledgerFinishSourceExcerptHashKind"], "sha256_of_exact_official_excerpt")
        self.assertEqual(got["goalieTarget"], "blocker_side")
        self.assertEqual(got["ledgerTargetSource"], correct_clip)
        self.assertEqual(got["ledgerTargetReplayWindowSeconds"], [41.6, 42.1])
        self.assertEqual(got["ledgerTargetReplaySha256"], "9b4ec256dfc58b213051f866445f626f585506e7f34a404e5a4c08543f11c6cf")
        self.assertNotIn("goalieTarget", enrich({**row, "clip": "https://www.nhl.com/video/different-event-999"}, annotations))
        self.assertEqual(enrich(dict(got), annotations), got)

        for override in (
            {"eventId": 1092}, {"shooterId": "8480209"}, {"goalieId": "8483576"},
            {"timeInPeriod": "18:36"}, {"officialShotType": "wrist"},
        ):
            bad = {**row, **override}
            bad_annotations, _ = collect(
                {"games": [], "skaters": {"8480208": [bad]}},
                collector=lambda *args, **kwargs: ([], []),
            )
            unchanged = enrich(dict(bad), bad_annotations)
            self.assertEqual(unchanged["clip"], old_clip)
            self.assertNotIn("ledgerRejectedClip", unchanged)
            self.assertEqual(unchanged["ledgerFinishSource"], old_clip)

    def test_player_card_mirrors_publish_the_corrected_batherson_clip(self):
        old_clip = "https://nhl.com/video/nsh-ott-pinto-scores-goal-against-matt-murray-6406627326112"
        correct_clip = "https://www.nhl.com/video/topic/highlights/nsh-ott-batherson-scores-goal-against-matt-murray-6406629011112"
        recap = "https://www.nhl.com/news/nashville-predators-ottawa-senators-game-recap-october-10-2026"
        row = {
            "gameId": "2026020076", "eventId": 1091, "shooterId": "8480208", "goalieId": "8483575",
            "shooterName": "Drake Batherson", "shooterLastName": "Batherson",
            "date": "2026-10-10", "period": 3, "timeInPeriod": "18:37",
            "officialShotType": "deflected", "emptyNet": False,
            "source": "https://api-web.nhle.com/v1/gamecenter/2026020076/play-by-play",
            "official_source": "https://api-web.nhle.com/v1/gamecenter/2026020076/play-by-play",
            "clip": old_clip, "finishingAction": "deflection", "ledgerFinishSource": old_clip,
        }
        annotations, _ = collect(
            {"games": [], "skaters": {"8480208": [row]}},
            collector=lambda *args, **kwargs: ([], []),
        )
        official = {
            "players": {
                "8480208": {"firstName": {"default": "Drake"}, "lastName": {"default": "Batherson"}, "positionCode": "R"},
                "8483575": {"firstName": {"default": "Matt"}, "lastName": {"default": "Murray"}, "positionCode": "G"},
            },
            "hands": {}, "skaters": {"8480208": [row]}, "goalies": {"8483575": [row]},
            "recap_annotations": annotations,
        }
        cards = build({}, {}, {}, {}, official)
        for role, pid in (("skaters", "8480208"), ("goalies", "8483575")):
            card = cards[role][pid]
            for field in ("official_goal_events", "joined_goal_events"):
                event = card[field][0]
                self.assertEqual(event["clip"], correct_clip)
                self.assertEqual(event["ledgerFinishSource"], recap)
                self.assertEqual(event["ledgerRejectedClip"]["source"], old_clip)
                self.assertEqual(event["finishingAction"], "deflection")
                self.assertEqual(event["goalieTarget"], "blocker_side")
                self.assertEqual(event["ledgerTargetSource"], correct_clip)


    def test_game_0506_exact_finish_receipts_and_legacy_corrections(self):
        pbp = "https://api-web.nhle.com/v1/gamecenter/2026020506/play-by-play"
        cases = [
            (275, 8483450, 8482076, 1, "10:25", "tip-in", None, "deflection"),
            (608, 8478398, 8482123, 2, "08:10", "wrist", "backhand", "wrist"),
            (660, 8480289, 8482123, 2, "12:01", "bat", "put_back", "put_back"),
            (757, 8485391, 8482076, 2, "19:58", "backhand", "backhand", "backhand"),
            (885, 8476460, 8482123, 3, "10:25", "snap", "snap", "snap"),
            (969, 8478398, 8482123, 3, "16:03", "wrist", "slap", "wrist"),
            (165, 8476392, None, 3, "19:40", "wrist", None, None),
        ]
        for eid, scorer, goalie, period, clock, shot, old, expected in cases:
            with self.subTest(eid=eid):
                row = dict(gameId="2026020506", eventId=eid, date="2026-12-10",
                           shooterId=scorer, goalieId=goalie, period=period, timeInPeriod=clock,
                           officialShotType=shot, official_source=pbp, emptyNet=goalie is None,
                           annotation_source=GAME_0506_LEGACY_RECAP, finishingAction=old)
                got = enrich(dict(row), {})
                self.assertEqual(got.get("finishingAction"), expected)
                self.assertEqual(got.get("ledgerFinishSource"),
                                 (pbp if eid == 608 else GAME_0506_RECAP) if expected else None)
                self.assertNotIn("goalieTarget", got)
                self.assertNotIn("edgeArea", got)
                self.assertNotIn("shooterArchetype", got)
                self.assertEqual(enrich(dict(got), {}), got)
                for override in ({"goalieId": 99}, {"period": 0}, {"officialShotType": "other"},
                                 {"date": "2026-12-09"}, {"emptyNet": True}, {"official_source": "other"}):
                    invalid = {**row, **override}
                    self.assertEqual(enrich(dict(invalid), {}), invalid)
                if old and old != expected:
                    self.assertEqual(got["ledgerPreviousFinish"], {"value": old, "source": GAME_0506_LEGACY_RECAP})
                    curated = dict(row, ledgerFinishSource="https://example.test/curated")
                    self.assertEqual(enrich(dict(curated), {}), curated)


    def test_connor_wrist_replaces_legacy_pass_stamped_as_pbp_on_both_mirrors(self):
        pbp = "https://api-web.nhle.com/v1/gamecenter/2026020506/play-by-play"
        row = dict(gameId="2026020506", eventId=608, date="2026-12-10",
                   shooterId=8478398, goalieId=8482123, period=2, timeInPeriod="08:10",
                   officialShotType="wrist", official_source=pbp, emptyNet=False,
                   annotation_source=GAME_0506_LEGACY_RECAP, finishingAction="backhand",
                   ledgerFinishSource=pbp,
                   clip="https://nhl.com/video/chi-wpg-connor-scores-goal-against-drew-commesso-6409541123112")
        for player_id in (8478398, "8478398"):
            corrected = enrich(dict(row, shooterId=player_id), {})
            self.assertEqual(corrected["finishingAction"], "wrist")
            self.assertEqual(corrected["ledgerFinishSource"], pbp)
            self.assertEqual(corrected["ledgerPreviousFinish"]["value"], "backhand")
            self.assertEqual(enrich(dict(corrected), {}), corrected)
        for change in ({"clip": "https://nhl.com/video/other-6409543273112"},
                       {"annotation_source": GAME_0506_RECAP},
                       {"ledgerFinishSource": "https://www.nhl.com/news/curated-source"}):
            candidate = dict(row, **change)
            self.assertEqual(enrich(dict(candidate), {}), candidate)

    def test_spencer_knight_exact_clip_receipts_do_not_mix_fields(self):
        cases = [
            ('2026020454', 634, 8474564, '2026-12-03', 2, '09:58', 'finishingAction', 'put_back', '6409246699112'),
            ('2026020353', 73, 8478460, '2026-11-19', 1, '01:59', 'goalieTarget', 'five_hole', '6408628193112'),
            ('2026020522', 839, 8482699, '2026-12-12', 3, '03:34', 'goalieTarget', 'glove_side', '6409637816112'),
            ('2026020312', 755, 8476460, '2026-11-14', 2, '16:05', 'finishingAction', 'one_timer', '6408390261112'),
            ('2026020305', 161, 8482671, '2026-11-12', 1, '09:00', 'finishingAction', 'one_timer', '6408313133112'),
        ]
        for game, event, scorer, date, period, clock, field, value, clip_id in cases:
            with self.subTest(game=game, event=event):
                row = dict(gameId=game, eventId=event, shooterId=scorer, goalieId=8481519,
                           shooterName="Verified Scorer", date=date, period=period,
                           timeInPeriod=clock, emptyNet=False)
                def compile_record(candidate):
                    return collect({"games": [], "skaters": {str(scorer): [candidate]}},
                                   collector=lambda *a, **k: ([], []))[0]
                evidence = compile_record(row)
                got = enrich(dict(row), evidence)
                self.assertEqual(got[field], value)
                source_field = "ledgerFinishSource" if field == "finishingAction" else "ledgerTargetSource"
                self.assertTrue(got[source_field].endswith(clip_id))
                for other in {"goalieTarget", "finishingAction", "shooterArchetype", "edgeArea"} - {field}:
                    self.assertNotIn(other, got)
                for bad in ({"period": 0}, {"timeInPeriod": "00:00"}, {"date": "2026-01-01"},
                            {"goalieId": 8482123}, {"shooterId": 10}, {"emptyNet": True}):
                    self.assertEqual(compile_record({**row, **bad}), {})
                self.assertEqual(enrich(dict(row, **{field: "curated"}), evidence)[field], "curated")


    def test_credited_touch_corrections_only_replace_exact_legacy_parser_rows(self):
        self.assertEqual(len(CREDITED_TOUCH_CORRECTIONS), 5)
        for (game, event, scorer, goalie), ref in CREDITED_TOUCH_CORRECTIONS.items():
            with self.subTest(game=game, event=event):
                row = {k: ref[k] for k in ("date", "period", "timeInPeriod", "officialShotType")}
                row.update(gameId=game, eventId=int(event), shooterId=int(scorer), goalieId=int(goalie),
                           emptyNet=False, finishingAction=ref["prior"], annotation_source=ref["prior_source"],
                           official_source=f"https://api-web.nhle.com/v1/gamecenter/{game}/play-by-play",
                           clip=ref["clip"].replace("https://www.nhl.com/", "https://nhl.com/"))
                result = enrich(dict(row), {})
                self.assertEqual(result["finishingAction"], ref["value"])
                self.assertEqual(result["ledgerFinishSource"], ref["clip"])
                self.assertEqual(result["ledgerPreviousFinish"], {"value": ref["prior"], "source": ref["prior_source"]})
                self.assertEqual(enrich(dict(result), {}), result)
                self.assertFalse({"goalieTarget", "shooterArchetype", "edgeArea"} & result.keys())
                for bad in ({"goalieId": -1}, {"timeInPeriod": "00:00"}, {"officialShotType": "other"},
                            {"emptyNet": True}, {"clip": "other"}, {"finishingAction": "other"},
                            {"ledgerFinishSource": "https://example.test/curated"}, {"annotation_source": "other"}):
                    self.assertEqual(enrich({**row, **bad}, {}), {**row, **bad})

if __name__ == "__main__":
    unittest.main()
