import unittest
from nhl_true_blender_engine.player_ledger_recaps import enrich


class ProviderGapMirrorsTest(unittest.TestCase):
    def test_pageau_finishing_action_separate_from_official_snap(self):
        source = "https://api-web.nhle.com/v1/gamecenter/2026020081/play-by-play"
        row = dict(gameId="2026020081", eventId=645, shooterId=8476419, goalieId=8476883,
                   date="2026-10-10", period=2, timeInPeriod="11:41", officialShotType="snap",
                   emptyNet=False, source=source,
                   clip="https://nhl.com/video/tbl-nyi-schaefer-scores-goal-against-andrei-vasilevskiy-6406623409112")
        for x in (row, row | dict(official_source=source, source="annotation")):
            fixed = enrich(dict(x), {})
            self.assertEqual((fixed["officialShotType"], fixed["finishingAction"]), ("snap", "deflection"))
            self.assertNotIn("goalieTarget", fixed)
            self.assertEqual(enrich(dict(fixed), {}), fixed)
        for change in (dict(shooterId=8485366), dict(goalieId=42), dict(timeInPeriod="11:42"),
                       dict(clip=None), dict(source="annotation"), dict(finishingAction="snap")):
            self.assertEqual(enrich(row | change, {}), row | change)

    def test_bains_does_not_inherit_buiums_release(self):
        recap = "https://www.nhl.com/news/carolina-hurricanes-vancouver-canucks-game-recap-october-20-2026"
        source = "https://api-web.nhle.com/v1/gamecenter/2026020150/play-by-play"
        row = dict(gameId="2026020150", eventId=629, shooterId=8483395, goalieId=8481611,
                   date="2026-10-20", period=2, timeInPeriod="13:07", officialShotType="wrist", emptyNet=False,
                   source=source, finishingAction="deflection", shot_origin_xy=[88,-3])
        key = ("2026020150", "629", "8483395", "8481611")
        parsed = {key: dict(source=recap, edgeArea="l_circle")}
        for x in (row, row | dict(official_source=source, source=recap, edgeArea="l_circle", edgeAreaSource=recap)):
            fixed = enrich(dict(x), parsed)
            self.assertNotIn("edgeArea", fixed)
            self.assertNotIn("edgeAreaSource", fixed)
            self.assertEqual(fixed["finishingAction"], "deflection")
            self.assertEqual(fixed["shot_origin_xy"], [88,-3])
            self.assertEqual(fixed["ledgerRejectedLegacyFields"]["edgeArea"]["source"], recap)
            self.assertEqual(enrich(dict(fixed), parsed), fixed)
        other = row | dict(edgeArea="l_circle", edgeAreaSource="independent")
        self.assertEqual(enrich(dict(other), parsed), other)
