import unittest

from nhl_true_blender_engine.player_ledger_snapshot_review import enrich, key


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

if __name__ == "__main__":
    unittest.main()
