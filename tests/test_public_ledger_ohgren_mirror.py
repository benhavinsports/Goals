import unittest

from nhl_true_blender_engine.player_ledger_recaps import enrich


class OhgrenMirrorTest(unittest.TestCase):
    def test_glove_side_correction_keeps_unrelated_evidence_and_checks_event(self):
        recap = "https://www.nhl.com/news/vancouver-canucks-san-jose-sharks-game-recap-october-29-2026"
        event = dict(gameId="2026020213", eventId=747, shooterId=8483499, goalieId=8482137,
                     date="2026-10-29", period=2, timeInPeriod="18:56", officialShotType="wrist",
                     emptyNet=False, source="https://api-web.nhle.com/v1/gamecenter/2026020213/play-by-play",
                     clip="https://nhl.com/video/van-sjs-ohgren-scores-goal-against-yaroslav-askarov-6407638495112",
                     finishingAction="wrist")
        legacy = event | dict(goalieTarget="blocker_side", ledgerTargetSource=recap)
        official, joined = enrich(dict(event), {}), enrich(dict(legacy), {})
        for row in (official, joined):
            self.assertEqual(row["goalieTarget"], "glove_side")
            self.assertTrue(row["ledgerTargetSource"].endswith("6407638781112"))
            self.assertEqual(row["finishingAction"], "wrist")
        self.assertEqual(joined["ledgerPreviousTarget"], {"value": "blocker_side", "source": recap})
        self.assertEqual(enrich(dict(joined), {}), joined)
        mixed = legacy | {"source": recap, "official_source": event["source"],
                          "ledgerTargetSource": official["ledgerTargetSource"]}
        self.assertEqual(enrich(dict(mixed), {})["goalieTarget"], "glove_side")
        self.assertEqual(enrich(mixed | {"source": "https://example.com"}, {})["goalieTarget"], "blocker_side")
        for changes in (dict(shooterId=1), dict(goalieId=1), dict(timeInPeriod="18:57"),
                        dict(clip=None), dict(emptyNet=True), dict(ledgerTargetSource="unrelated")):
            self.assertEqual(enrich(dict(legacy | changes), {}), legacy | changes)
