"""Source-only G11 appearance count reconciliation: no selection overrides."""
import unittest
from nhl_true_blender_engine.historical_shots import (
    reconcile_dated_pressure_with_official_pbp)


class DatedG11PressureSourceTests(unittest.TestCase):
    def setUp(self):
        self.first='2026020308'
        self.second='2026020292'
        self.player_id='8482000'
        self.source={
            'appearances':[
                {'gameId':self.first,'date':'2026-11-12',
                 'sourceUrl':f'https://api-web.nhle.com/v1/gamecenter/{self.first}/boxscore',
                 'shotsOnGoal':None},
                {'gameId':self.second,'date':'2026-11-10',
                 'sourceUrl':f'https://api-web.nhle.com/v1/gamecenter/{self.second}/boxscore',
                 'shotsOnGoal':None},
            ],
            'recentAppearanceShots':[2,0],
        }
        self.events=[
            {'gameId':self.first,'date':'2026-11-12',
             'shooterId':self.player_id,'eventId':'20',
             'type':'shot-on-goal'},
            {'gameId':self.first,'date':'2026-11-12',
             'shooterId':self.player_id,'eventId':'21','type':'goal'},
            # A second game with no shot by this player remains a real
            # appearance because its official boxscore says they played.
            {'gameId':self.second,'date':'2026-11-10',
             'shooterId':'other-player','eventId':'10','type':'shot-on-goal'},
        ]
        self.verified={self.first,self.second}

    def reconcile(self,source=None,events=None,verified=None):
        return reconcile_dated_pressure_with_official_pbp(
            self.source if source is None else source,
            self.events if events is None else events,
            self.player_id,'2026-11-19',
            self.verified if verified is None else verified)

    def test_exact_official_source_alignment_including_actual_zero_game(self):
        rows,review=self.reconcile()
        self.assertEqual([r['shotsOnGoal'] for r in rows],[2,0])
        self.assertTrue(review['pbpBoxscoreSogReconciled'])
        self.assertTrue(review['sourceCountsValidatedAgainstOfficialPbpEveryGame'])
        self.assertFalse(review['newZeroShotAppearancesInvented'])
        self.assertIsNone(self.source['appearances'][0]['shotsOnGoal'])
        self.assertIsNone(self.source['appearances'][1]['shotsOnGoal'])

    def test_never_invent_total_when_pbp_disagrees(self):
        source={**self.source,'recentAppearanceShots':[3,0]}
        rows,review=self.reconcile(source=source)
        self.assertIsNone(rows)
        self.assertEqual(review['reason'],'OFFICIAL_PBP_AND_BOXSCORE_SHOTS_DISAGREE')

    def test_conflicting_individual_game_observation_rejected(self):
        source={**self.source,
                'appearances':[{'shotsOnGoal':1,**{k:v for k,v in self.source['appearances'][0].items() if k!='shotsOnGoal'}},
                                self.source['appearances'][1]]}
        source['appearances'][0]['shotsOnGoal']=1
        rows,review=self.reconcile(source=source)
        self.assertIsNone(rows)
        self.assertEqual(review['reason'],'UNVERIFIED_OR_CONFLICTING_SOURCE_APPEARANCE')

    def test_no_post_slate_source_or_unverified_game(self):
        post={**self.source,'appearances':[{
            **self.source['appearances'][0],'date':'2026-11-19'},
            self.source['appearances'][1]]}
        self.assertIsNone(self.reconcile(source=post)[0])
        self.assertIsNone(self.reconcile(verified={self.first})[0])

    def test_source_date_must_match_pbp_not_just_be_prior(self):
        wrong={**self.source,'appearances':[{
            **self.source['appearances'][0],'date':'2026-11-11'},
            self.source['appearances'][1]]}
        self.assertIsNone(self.reconcile(source=wrong)[0])

    def test_cannot_claim_boxscore_from_unrelated_url(self):
        other={**self.source,'appearances':[{
            **self.source['appearances'][0],
            'sourceUrl':'https://some-fan-blog.com/unknown'},
            self.source['appearances'][1]]}
        self.assertIsNone(self.reconcile(source=other)[0])


if __name__=='__main__':
    unittest.main()
