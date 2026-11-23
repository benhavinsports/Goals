"""G16 uses source-comparable GOALS, not shots or source-missing shortcuts.

All players, game IDs and numerical values below are synthetic test fixtures:
no historical or live Core is predetermined by these unit tests.
"""
import unittest
from nhl_true_blender_engine.engine import (
    _route_vector, _dominates, _g16_shared_method, finalist_route_evidence,\n    g16_cross_game_finalists)


def comparable_ev(goalie_rank, def_goals, def_peer, source_population='dated-PBP-cohort',
                  valid=True, edge_rank=None):
    goalie_zone={'shotsAgainst':30,'goalsAgainst':6}
    if edge_rank is not None:
        goalie_zone['leagueSavePctgPercentile']=edge_rank
    peer_zone={'shotsAgainst':30,'goalsAgainst':6,
               'peerGoaliesSampled':35,
               'samplePeerSavePctgPercentile':goalie_rank}
    return {
        'slateDate':'2026-11-19','routeZone':'LOW_SLOT',
        'opponentGoalieZone':goalie_zone,
        'opponentDefenseZone':{
            'independentGoalConcessionReview':True,
            'goalsAgainstPerGame':def_goals,
            'peerMedianGoalsAgainstPerGame':def_peer,
            'goalsAgainst':int(def_goals*10),
            'gameCount':10,
            'positiveConcessionBases':['GOALS_AGAINST_PEER'] if def_goals>def_peer else [],
            'attemptsPerGame':900,
            'peerMedianAttemptsPerGame':1,
        },
        'goalieProfileSourceUrl':'https://api-web.nhle.com/goalie',
        'defensiveCoverageSourceUrl':'https://api-web.nhle.com/coverage',
        'goalieStatus':'EXPECTED','deploymentStatus':'PROJECTED',
        'independentGoaliePbpPeerZone':peer_zone,
        'independentGoaliePbpPeerPopulationId':source_population,
        'independentGoaliePbpPeerPopulationStable':valid,
        'independentGoaliePbpPeerSampleAsOf':'2026-11-19',
        'independentGoaliePbpPeerSourceUrl':'https://api-web.nhle.com/pbp',
    }


def item(game_id,pid,pct,goals,peer):
    zone='LOW_SLOT'
    ev=comparable_ev(pct,goals,peer)
    goalie={'goalieId':pid+'g','status':'EXPECTED',
            'weakZones':{zone:ev['opponentGoalieZone']}}
    peer_data={
        'goalieId':pid+'g','team':'AWY','historicalSampleAsOf':'2026-11-19',
        'samplePeerPopulationId':ev['independentGoaliePbpPeerPopulationId'],
        'samplePeerPopulationStable':True,
        'weakZones':{zone:ev['independentGoaliePbpPeerZone']},
    }
    wrapper=lambda url,data:{
        'sourceUrl':url,'observedAt':'2026-11-19T14:00:00+00:00','data':data}
    game={'id':game_id,'date':'2026-11-19','away':'AWY','home':'HME',
          'coverage':{'HME':wrapper(
              'https://api-web.nhle.com/coverage',{
                  'zoneConcessions':{zone:ev['opponentDefenseZone']}})},
          'goaliePeerContexts':{pid+'g':wrapper(
              'https://api-web.nhle.com/pbp',peer_data)}}
    player={'id':pid,'name':'Anonymous shooter '+pid,
            'deployment':wrapper('https://api-web.nhle.com/deployment',{'status':'PROJECTED'})}
    return {'game':game,'attackTeam':'HME',
            'targetGoalie':wrapper('https://api-web.nhle.com/goalie',goalie),
            'candidate':{'player':player,'release':{
                'zone':zone,'ownedGoals':1,'attempts':5}}}


class G16EvidenceFidelityTests(unittest.TestCase):
    def test_g16_only_supplement_does_not_rewrite_g0_source_context(self):
        record=item('game-A','a',.1,.6,.5)
        game=record['game']
        original_context=game['goaliePeerContexts']
        game['g16GoaliePeerContexts']={'ag':original_context['ag']}
        game['goaliePeerContexts']={}
        ev=finalist_route_evidence(record)
        self.assertEqual(ev['independentGoaliePbpPeerPopulationId'],
                         'dated-PBP-cohort')
        self.assertTrue(ev['independentGoaliePbpPeerPopulationStable'])
        self.assertEqual(game['goaliePeerContexts'],{})
        self.assertEqual(record['targetGoalie']['data']['goalieId'],'ag')

    def test_below_peer_defense_is_measured_not_missing(self):
        observed=comparable_ev(.26,.2,.21,edge_rank=.26)
        observed['opponentDefenseZone']['positiveConcessionBases']=[]
        vector=_route_vector(observed)
        self.assertIsNotNone(vector)
        self.assertAlmostEqual(vector[2]['G9_OFFICIAL_GOALS_CONCEDED_VS_SAME_ORIGIN_PEER'],.2/.21)
        self.assertNotIn('ATTEMPTS',str(vector).upper())

    def test_shared_pbp_cohort_cannot_be_confused_with_different_cohort(self):
        first=_route_vector(comparable_ev(.1,.5,.2,source_population='sample-A'))
        other=_route_vector(comparable_ev(.2,.4,.2,source_population='sample-B'))
        self.assertIsNone(_g16_shared_method(first,other))
        self.assertFalse(_dominates(first,other))

    def test_no_stable_source_cannot_be_used_as_preferred_method(self):
        stale=_route_vector(comparable_ev(.1,.5,.2,valid=False))
        self.assertIsNone(stale)
        older=_route_vector(comparable_ev(.1,.5,.2,edge_rank=.2,valid=False))
        self.assertIsNotNone(older)
        self.assertEqual(older[0].split('|')[0],
                         'NHL_EDGE_LEAGUE_SAVEPCTG_PERCENTILE')

    def test_contradictory_independent_goalie_sources_cannot_break_tie(self):
        first=_route_vector(comparable_ev(.1,.5,.2,edge_rank=.8))
        second=_route_vector(comparable_ev(.2,.4,.2,edge_rank=.1))
        self.assertIsNotNone(_g16_shared_method(first,second))
        self.assertFalse(_dominates(first,second))
        self.assertFalse(_dominates(second,first))

    def test_original_three_other_game_dominators_only(self):
        # Each challenger is source-comparable and genuinely stronger on
        # goalie weakness + measured goals-conceded/zone-peer ratio. A fourth
        # candidate is eliminated by 3 different games, not by a quota or
        # manually assigned scoring-path label.
        finalists=[item('game-A','a',.1,.6,.5),
                   item('game-B','b',.3,.2,.21),
                   item('game-C','c',.04,.7,.5),
                   item('game-D','d',.2,.5,.5)]
        retained, receipt=g16_cross_game_finalists(finalists,3)
        self.assertEqual({r['candidate']['player']['id'] for r in retained},
                         {'a','c','d'})
        self.assertEqual(receipt['excludedPlayerIds'],['b'])
        self.assertTrue(receipt['separated'])
        row=next(r for r in receipt['finalists'] if r['playerId']=='b')
        self.assertEqual(set(row['dominatedBy']),{'a','c','d'})
        self.assertTrue(all('OFFICIAL_PBP_STABLE_PEERS:dated-PBP-cohort' in method
                            for method in row['dominatedBySharedMethods'].values()))

    def test_original_no_forced_three_when_source_not_comparable(self):
        pool=[item('game-A','a',.1,.6,.5),
              item('game-B','b',.3,.2,.21),
              item('game-C','c',.04,.7,.5),
              item('game-D','d',.2,.5,.5)]
        pool[0]['game']['goaliePeerContexts']['ag']['data'][
            'samplePeerPopulationStable']=False
        pool[2]['game']['goaliePeerContexts']['cg']['data'][
            'samplePeerPopulationStable']=False
        pool[3]['game']['goaliePeerContexts']['dg']['data'][
            'samplePeerPopulationStable']=False
        retained,receipt=g16_cross_game_finalists(pool,3)
        self.assertEqual(len(retained),4)
        self.assertFalse(receipt['separated'])


if __name__=='__main__':
    unittest.main()
