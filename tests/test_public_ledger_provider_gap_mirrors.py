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

    def test_overtime_receipts_distinguish_same_event_number_and_preserve_other_fields(self):
        for game, date, clock, shooter, goalie, shot, field, val, other in [
            ("2026020108", "2026-10-15", "03:14", 8482671, 8475683, "snap", "edgeArea", "l_circle", "goalieTarget"),
            ("2026020301", "2026-11-12", "02:08", 8481596, 8475809, "wrist", "goalieTarget", "blocker_side", "edgeArea"),
        ]:
            url = f"https://api-web.nhle.com/v1/gamecenter/{game}/play-by-play"
            row = dict(gameId=game, eventId=1108, date=date, period=4, timeInPeriod=clock,
                       shooterId=shooter, goalieId=goalie, officialShotType=shot, emptyNet=False, source=url)
            for x in (row, row | dict(official_source=url, source="joined annotation")):
                fixed = enrich(dict(x), {})
                self.assertEqual(fixed[field], val)
                self.assertEqual(fixed["officialShotType"], shot)
                self.assertNotIn(other, fixed)
                self.assertNotIn("finishingAction", fixed)
                self.assertEqual(enrich(dict(fixed), {}), fixed)
            for change in (dict(period=1), dict(timeInPeriod="08:08"), dict(goalieId=4), dict(emptyNet=True),
                           dict(source="wrong"), {field: "contradictory-existing"}):
                self.assertEqual(enrich(row | change, {}), row | change)

    def test_bratt_breakaway_finish_preserves_existing_five_hole_receipt(self):
        source = "https://api-web.nhle.com/v1/gamecenter/2026020254/play-by-play"
        row = dict(gameId="2026020254", eventId=1123, shooterId=8479407, goalieId=8476412,
                   date="2026-11-05", period=4, timeInPeriod="01:26", officialShotType="wrist",
                   emptyNet=False, source=source, goalieTarget="five_hole", ledgerTargetSource="prior exact clip")
        for x in (row, row | dict(official_source=source, source="joined source")):
            actual = enrich(dict(x), {})
            self.assertEqual(actual["finishingAction"], "wrist")
            self.assertEqual(actual["officialShotType"], "wrist")
            self.assertEqual(actual["goalieTarget"], "five_hole")
            self.assertEqual(actual["ledgerTargetSource"], "prior exact clip")
            self.assertNotIn("edgeArea", actual)
            self.assertEqual(enrich(dict(actual), {}), actual)
        for change in (dict(eventId=1124), dict(goalieId=8476413), dict(timeInPeriod="01:27"),
                       dict(emptyNet=True), dict(finishingAction="existing"), dict(source="untrusted")):
            self.assertEqual(enrich(row | change, {}), row | change)

    def test_vilmanis_second_goal_gets_only_the_credited_left_circle_release(self):
        source = "https://api-web.nhle.com/v1/gamecenter/2026020248/play-by-play"
        row = dict(gameId="2026020248", eventId=982, shooterId=8483771, goalieId=8481519,
                   date="2026-11-04", period=3, timeInPeriod="11:01", officialShotType="slap",
                   emptyNet=False, source=source, goalieTarget="blocker_side")
        for mirror in (row, row | dict(official_source=source, source="joined annotation")):
            fixed = enrich(dict(mirror), {})
            self.assertEqual(fixed["edgeArea"], "l_circle")
            self.assertEqual(fixed["officialShotType"], "slap")
            self.assertEqual(fixed["goalieTarget"], "blocker_side")
            self.assertNotIn("finishingAction", fixed)
            self.assertEqual(enrich(dict(fixed), {}), fixed)
        for change in (dict(eventId=981), dict(period=1), dict(timeInPeriod="11:02"),
                       dict(goalieId=1), dict(source="untrusted"), dict(edgeArea="existing")):
            self.assertEqual(enrich(row | change, {}), row | change)

    def test_mercer_right_circle_release_does_not_inherit_pionk_blocker_target(self):
        source = "https://api-web.nhle.com/v1/gamecenter/2026020434/play-by-play"
        row = dict(gameId="2026020434", eventId=658, shooterId=8482110, goalieId=8482123,
                   date="2026-11-30", period=2, timeInPeriod="13:33", officialShotType="wrist",
                   emptyNet=False, source=source, finishingAction="one_timer")
        for x in (row, row | dict(official_source=source, source="annotation")):
            fixed = enrich(dict(x), {})
            self.assertEqual(fixed["edgeArea"], "r_circle")
            self.assertEqual(fixed["officialShotType"], "wrist")
            self.assertEqual(fixed["finishingAction"], "one_timer")
            self.assertNotIn("goalieTarget", fixed)
            self.assertEqual(enrich(dict(fixed), {}), fixed)
        for change in (dict(eventId=180), dict(period=1), dict(timeInPeriod="13:34"),
                       dict(goalieId=1), dict(source="untrusted"), dict(edgeArea="existing")):
            self.assertEqual(enrich(row | change, {}), row | change)
