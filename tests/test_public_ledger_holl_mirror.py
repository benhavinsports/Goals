import unittest

from nhl_true_blender_engine.player_ledger_recaps import enrich


class HollMirrorTest(unittest.TestCase):
    def test_exact_recap_applies_to_both_views_preserving_prior_claim(self):
        exact = {
            "gameId": "2026020106", "eventId": 968, "shooterId": 8475718, "goalieId": 8482487,
            "date": "2026-10-14", "period": 3, "timeInPeriod": "12:29", "officialShotType": "snap",
            "emptyNet": False, "official_source": "https://api-web.nhle.com/v1/gamecenter/2026020106/play-by-play",
            "clip": "https://nhl.com/video/mtl-wsh-holl-scores-goal-against-jakub-dobes-6406881892112",
        }
        prior = "https://www.nhl.com/video/mtl-wsh-holl-scores-goal-against-jakub-dobes-6406881892112"
        shooter = enrich(exact | {"finishingAction": "wrist"}, {})
        goalie = enrich(exact | {"finishingAction": "snap", "ledgerFinishSource": prior}, {})
        self.assertEqual(shooter["finishingAction"], goalie["finishingAction"])
        self.assertEqual(shooter["ledgerFinishSource"], goalie["ledgerFinishSource"])
        self.assertEqual(goalie["ledgerPreviousFinish"], {"value": "snap", "source": prior})
        self.assertEqual(goalie["officialShotType"], "snap")
        for override in ({"shooterId": 42}, {"goalieId": 42}, {"timeInPeriod": "00:05"}, {"clip": None},
                         {"official_source": prior}, {"emptyNet": True}):
            self.assertNotIn("ledgerFinishSource", enrich(exact | override, {}))
