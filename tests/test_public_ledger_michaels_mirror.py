import unittest

from nhl_true_blender_engine.player_ledger_recaps import enrich


class MichaelsMirrorTest(unittest.TestCase):
    def test_exact_wrong_actor_label_replaced_and_no_other_evidence_changes(self):
        src = "https://www.nhl.com/video/dal-edm-michaels-scores-goal-against-casey-desmith-6409870895112"
        raw = dict(gameId="2026020557", eventId=384, shooterId=8486161, goalieId=8479193,
                   date="2026-12-17", period=1, timeInPeriod="16:25", officialShotType="snap",
                   emptyNet=False, source="https://api-web.nhle.com/v1/gamecenter/2026020557/play-by-play",
                   clip=src, shooterArchetype="interior_receiver")
        old = dict(raw, finishingAction="backhand", ledgerFinishSource=src)
        official, joined = enrich(dict(raw), {}), enrich(dict(old), {})
        for result in (official, joined):
            self.assertEqual((result["finishingAction"], result["ledgerFinishSource"]), ("snap", src))
            self.assertEqual((result["shooterArchetype"], result["officialShotType"]), ("interior_receiver", "snap"))
            self.assertNotIn("goalieTarget", result)
        self.assertEqual(joined["ledgerPreviousFinish"], {"value": "backhand", "source": src})
        self.assertEqual(enrich(dict(joined), {}), joined)
        for change in (dict(goalieId=42), dict(eventId=1), dict(timeInPeriod="16:26"), dict(emptyNet=True),
                       dict(source="https://example.com"), dict(clip=None), dict(ledgerFinishSource="unrelated")):
            unchanged = old | change
            self.assertEqual(enrich(dict(unchanged), {}), unchanged)
