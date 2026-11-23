"""Archived NHL zone vocabulary must survive legacy/raw and new receipt joins.

This is source/identity correctness, never an additional player selection gate.
"""
import json
import unittest
from nhl_true_blender_engine.storage import open_db
from nhl_true_blender_engine.enrichment import attach


class ArchivedZoneProjectionTest(unittest.TestCase):
    def test_raw_historical_low_slot_matches_new_source_zone_without_mutating_source(self):
        con=open_db(':memory:')
        date='2026-11-19'
        game_id='2026020356'
        source='https://api-web.nhle.com/v1/gamecenter/2026020310/play-by-play'
        raw_release={'zone':'Low Slot',
                     'allRoutes':[{'zone':'Low Slot','sog':5,'ownedGoals':2}],
                     'ownedGoals':2,'attempts':5,
                     'sourceType':'OFFICIAL_RINK_SOURCE'}
        new_coverage={'sourceType':'OFFICIAL_HISTORICAL_NHL_PLAY_BY_PLAY',
                      'attackingTeam':'ANA','defendingTeam':'COL',
                      'zoneConcessions':{'LOW_SLOT':{
                          'independentGoalConcessionReview':True,
                          'goalsAgainst':9}},
                      'greenWeakZones':['LOW_SLOT'],'redStrongZones':[]}
        con.execute('INSERT INTO evidence VALUES(?,?,?,?,?,?,?,?,?)',
                    ('unaltered-legacy-release',date,'PROJECTED',game_id,
                     '8481538','PLAYER_RELEASE',source,
                     '2026-11-19T13:01:00Z',json.dumps(raw_release)))
        con.execute('INSERT INTO evidence VALUES(?,?,?,?,?,?,?,?,?)',
                    ('new-zone-names',date,'PROJECTED',game_id,None,
                     'TEAM_COVERAGE',source,
                     '2026-11-19T13:04:00Z',json.dumps(new_coverage)))
        snapshot={'games':[{
            'id':game_id,'date':date,'away':'ANA','home':'COL',
            'rosters':{'ANA':{'sourceUrl':source,'observedAt':'2026-11-19T13:00:00Z',
                              'data':{'players':[{'id':'8481538','name':'Test Shooter'}]}},
                       'COL':{'sourceUrl':source,'observedAt':'2026-11-19T13:00:00Z',
                              'data':{'players':[]}}},
            'goalies':{},'coverage':{},'context':{}}]}
        attach(con,snapshot,date,'PROJECTED')
        game=snapshot['games'][0]
        player=game['rosters']['ANA']['data']['players'][0]
        release=player['release']['data']
        coverage=game['coverage']['ANA']['data']
        self.assertEqual(release['zone'],'LOW_SLOT')
        self.assertEqual(release['sourceZone'],'Low Slot')
        self.assertEqual(release['allRoutes'][0]['zone'],'LOW_SLOT')
        self.assertIn(release['zone'],coverage['zoneConcessions'])
        self.assertIn(release['zone'],coverage['greenWeakZones'])
        persisted=json.loads(con.execute(
            "SELECT payload FROM evidence WHERE evidence_id='unaltered-legacy-release'"
        ).fetchone()[0])
        self.assertEqual(persisted['zone'],'Low Slot')
        con.close()


if __name__=='__main__':
    unittest.main()
