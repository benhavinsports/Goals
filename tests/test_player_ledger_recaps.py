import unittest

from nhl_true_blender_engine.player_ledger_recaps import collect, enrich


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

if __name__ == "__main__":
    unittest.main()
