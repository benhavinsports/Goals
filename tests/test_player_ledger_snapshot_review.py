import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from nhl_true_blender_engine.player_ledger_snapshot_review import enrich, key, load


class SnapshotReviewTest(unittest.TestCase):
    def test_exact_event_keeps_unrelated_fields_and_only_fills_verified_missing_field(self):
        src = "https://www.nhl.com/video/nhl-goal-1234567890123"
        event = dict(gameId="2026020001", eventId=1, shooterId=21, goalieId=31, date="2026-12-01",
                     period=1, timeInPeriod="05:43", officialShotType="wrist", emptyNet=False,
                     source="https://api-web.nhle.com/v1/gamecenter/2026020001/play-by-play", clip=src)
        receipt = dict(event, fields={"goalieTarget": {"value": "five_hole", "source": src, "type": "official_clip"}})
        look = {key(event): receipt}
        got = enrich(dict(event, finishingAction="snap"), look)
        self.assertEqual(got["goalieTarget"], "five_hole")
        self.assertEqual(got["ledgerTargetSource"], src)
        self.assertEqual(got["finishingAction"], "snap")
        self.assertEqual(enrich(dict(event, goalieTarget="glove_side"), look)["goalieTarget"], "glove_side")
        for bad in ({"clip": "https://www.nhl.com/video/other-1234567890124"}, {"shooterId": 20},
                    {"emptyNet": True}, {"timeInPeriod": "05:42"}, {"officialShotType": "snap"},
                    {"source": "https://www.nhl.com/news/recap"}):
            self.assertNotIn("goalieTarget", enrich({**event, **bad}, look))

    def test_review_can_attach_missing_receipt_without_overwriting_legacy_value(self):
        src = "https://www.nhl.com/news/exact-dated-recap"
        event = dict(gameId="2026020260", eventId=665, shooterId=8483490, goalieId=8477035,
                     date="2026-11-05", period=2, timeInPeriod="06:15", officialShotType="wrist", emptyNet=False,
                     source="https://api-web.nhle.com/v1/gamecenter/2026020260/play-by-play",
                     annotation_source=src, goalieTarget="blocker_side")
        receipt = dict(event, fields={"goalieTarget": {"value": "blocker_side", "source": src, "type": "official_recap"}})
        look = {key(event): receipt}
        self.assertEqual(enrich(dict(event), look)["ledgerTargetSource"], src)
        self.assertNotIn("ledgerTargetSource", enrich({**event, "goalieTarget": "glove_side"}, look))
        self.assertEqual(enrich({**event, "ledgerTargetSource": "separate"}, look)["ledgerTargetSource"], "separate")

    def test_wrong_event_recap_cannot_poison_another_goal_or_replace_independent_receipt(self):
        src = "https://www.nhl.com/news/exact-dated-recap"
        first = dict(gameId="2026020260", eventId=624, shooterId=8483490, goalieId=8477035,
                     date="2026-11-05", period=2, timeInPeriod="03:37", officialShotType="wrist", emptyNet=False,
                     official_source="https://api-web.nhle.com/v1/gamecenter/2026020260/play-by-play",
                     annotation_source=src, goalieTarget="blocker_side")
        receipt = dict(first, fields={"goalieTarget": {
            "value": "blocker_side", "source": src, "type": "official_recap",
            "disposition": "wrong_event", "observation": "The recap applies the claim to the later goal.",
        }})
        look = {key(first): receipt}
        got = enrich(dict(first), look)
        self.assertNotIn("goalieTarget", got)
        self.assertEqual(got["ledgerRejectedLegacyFields"]["goalieTarget"]["source"], src)
        already_sourced = enrich({**first, "ledgerTargetSource": src, "finishingAction": "wrist"}, look)
        self.assertNotIn("goalieTarget", already_sourced)
        self.assertNotIn("ledgerTargetSource", already_sourced)
        self.assertEqual(already_sourced["finishingAction"], "wrist")
        self.assertEqual(enrich(already_sourced, look), already_sourced)
        for other in ({"eventId": 665, "timeInPeriod": "06:15"}, {"annotation_source": "independent"},
                      {"ledgerTargetSource": "independent"}, {"goalieTarget": "glove_side"}):
            self.assertEqual(enrich({**first, **other}, look)["goalieTarget"],
                             other.get("goalieTarget", "blocker_side"))

    def test_zellweger_wrong_actor_removes_captured_redirect_only(self):
        reviews = load()
        eid = ("2026020092", "77", "8482803", "8484170")
        row = reviews[eid]
        src = row["fields"]["shooterArchetype"]["source"]
        goal = {k: v for k, v in row.items() if k in (
            "gameId", "eventId", "shooterId", "goalieId", "date", "period", "timeInPeriod", "officialShotType")}
        contaminated = dict(goal, source="https://api-web.nhle.com/v1/gamecenter/2026020092/play-by-play",
                            clip=src, emptyNet=False, edgeArea="l_point", finishingAction="deflection",
                            ledgerFinishSource=src, shooterArchetype="net_front_redirector", shooterArchetypeSource=src)
        clean = enrich(dict(contaminated), reviews)
        self.assertEqual(set(clean["ledgerRejectedLegacyFields"]), {"finishingAction", "shooterArchetype"})
        self.assertNotIn("shooterArchetype", clean)
        self.assertNotIn("finishingAction", clean)
        self.assertEqual((clean["officialShotType"], clean["edgeArea"]), ("snap", "l_point"))
        self.assertEqual(enrich(dict(clean), reviews), clean)
        recap = "https://www.nhl.com/news/buffalo-sabres-montreal-canadiens-game-recap-october-13-2026"
        independent = enrich(dict(contaminated, finishingAction="wrist", ledgerFinishSource=recap), reviews)
        self.assertEqual((independent["finishingAction"], independent["ledgerFinishSource"]), ("wrist", recap))
        for changed in (dict(shooterId=123), dict(goalieId=123), dict(timeInPeriod="02:17"),
                        dict(eventId=78), dict(shooterArchetypeSource=recap)):
            self.assertEqual(enrich(dict(contaminated, **changed), reviews)["shooterArchetype"], "net_front_redirector")

    def test_colton_dach_postava_five_hole_receipt_is_pinned_to_exact_goal(self):
        index = load()
        event = ("2026020187", "1086", "8482703", "8485545")
        receipt = index[event]["fields"]["goalieTarget"]
        self.assertEqual(receipt["value"], "five_hole")
        self.assertEqual(receipt["type"], "official_recap")
        self.assertEqual(receipt["source"], "https://www.nhl.com/oilers/news/live-updates-oilers-vs-red-wings")
        self.assertEqual(receipt["source_excerpt"], "through the legs of Postava")
        self.assertEqual(receipt["source_sha256"], receipt["source_excerpt_sha256"])

    def test_independent_reporting_is_exact_event_only_and_cannot_overwrite(self):
        source = "https://www.espn.com/nhl/recap?gameId=401892856"
        event = dict(gameId="2026020461", eventId=697, shooterId=8480459,
                     goalieId=8482123, date="2026-12-04", period=2,
                     timeInPeriod="17:28", officialShotType="backhand", emptyNet=False,
                     official_source="https://api-web.nhle.com/v1/gamecenter/2026020461/play-by-play")
        recap = dict(type="independent_recap", value="put_back", source=source,
                     publisher="Associated Press", provider_game_id="401892856",
                     source_sha256="a"*64, observation="AP identifies credited rebound with 2:32 left in the second.")
        def reviewed(record, candidate):
            return enrich(dict(candidate), {key(event): dict(event, fields={"finishingAction": record})})
        self.assertEqual(reviewed(recap, event)["ledgerFinishSource"], source)
        self.assertEqual(reviewed(recap, dict(event, finishingAction="backhand"))["finishingAction"], "backhand")
        self.assertEqual(reviewed(recap, dict(event, ledgerFinishSource="already sourced"))["ledgerFinishSource"], "already sourced")
        self.assertNotIn("ledgerFinishSource", reviewed(recap, dict(event, timeInPeriod="17:29")))
        for changes in ({"publisher": "unknown"}, {"source": "https://espn.com.evil.test/nhl/recap?gameId=401892856"},
                        {"provider_game_id": "401892858"}, {"source_sha256": ""}, {"observation": ""},
                        {"disposition": "wrong_event"}):
            self.assertNotIn("ledgerFinishSource", reviewed({**recap, **changes}, event))

    def test_snapshot_rejects_a_second_scorer_for_one_credited_goal(self):
        row = dict(gameId="2026020001", eventId=1, shooterId=21, goalieId=31, nhl_play_by_play_sha256="0"*64,
                   fields={"finishingAction": {"value": "deflection", "source_sha256": "1"*64}})
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "events.json"
            path.write_text(json.dumps({"events": [row, dict(row, shooterId=99)]}))
            with self.assertRaisesRegex(ValueError, "duplicate reviewed goal"):
                load(path)

if __name__ == "__main__":
    unittest.main()
