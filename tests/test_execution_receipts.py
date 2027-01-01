import unittest
from unrestricted.run_from_nhl import choose_projected_goalie, instant, lineup_source_receipts, restore_ledger_units, restore_current_lineup_observations

class ExecutionReceiptTests(unittest.TestCase):
    def test_latest_same_source_confirmation_and_conflict(self):
        def row(i, stamp, source, preferred=False):
            return {'data':{'goalieId':i,'status':'CONFIRMED','projectedPreferred':preferred},'observedAt':stamp,'sourceUrl':source}
        old=row('old','2026-12-31T13:00:00Z','Rotowire',True)
        new=row('new','2026-12-31T17:00:00Z','Rotowire')
        t=instant('2026-12-31T18:00:00Z'); p='2026-12-31T19:00:00Z'
        self.assertEqual(choose_projected_goalie([old,new],t,p)[0],'new')
        self.assertIsNone(choose_projected_goalie([old,dict(new,sourceUrl='Conflicting source')],t,p)[0])
        self.assertEqual(choose_projected_goalie([old,dict(new,observedAt='2026-12-31T19:00:00Z')],t,p)[0],'old')
    def test_report_incomplete_without_fabricating_members(self):
        game={'game_id':'7','start_utc':'2026-12-31T19:00:00Z','home_team':'A','away_team':'B'}
        rows=[{'game_id':'7','team':'A','player_id':str(i),'projected_units':['EV:F1']} for i in (1,2)]
        r=lineup_source_receipts([game],rows)[0]['teams']['A']
        self.assertEqual(r['unit_counts']['EV:F1'],2)
        self.assertEqual(r['unit_counts']['EV:D1'],0)
        self.assertIn('EV:F1',r['incomplete_units'])
        self.assertEqual([p['player_id'] for p in r['units']['EV:F1']],['1','2'])
    def test_ledger_does_not_replace_current_line_or_use_postpuck(self):
        ledger={'as_of':'2026-12-31T20:00:00Z','slate':{'date':'2026-12-31'},'games':[{'game_id':'7','start_utc':'2026-12-31T19:00:00Z'}]}
        roster=[{'game_id':'7','team':'A','player_id':'1','projected_units':['EV:F1']}]
        r={'game_id':'7','team':'A','player_id':'1','unit':'EV:F2','mode':'projected','date':'2026-12-31','source':'lineup','published_at':'2026-12-31T18:00:00Z'}
        restore_ledger_units(dict(ledger,deployments=[r,dict(r,unit='PP:PP1',published_at='2026-12-31T19:15:00Z')]),roster)
        self.assertEqual(roster[0]['projected_units'],['EV:F1'])
        restore_ledger_units(dict(ledger,deployments=[dict(r,unit='PP:PP1')]),roster)
        self.assertEqual(roster[0]['projected_units'],['EV:F1','PP:PP1'])
    def test_ledger_exact_missing_unit_recovered_not_wrong_date_or_team(self):
        from unrestricted.nhl_projected_lineups import ROTOWIRE, ROTOWIRE_ADV
        g={'game_id':'7','start_utc':'2026-12-31T19:00:00Z'}
        ledger={'as_of':'2026-12-31T18:00:00Z','games':[g]}
        p={'game_id':'7','team':'A','player_id':'1','projected_units':[]}
        o={'game_id':'7','team':'A','player_id':'1','mode':'projected','source':ROTOWIRE,'published_at':'2026-12-31T17:00:00Z','projected_units':['EV:F1'],'unit_source_by_unit':{'EV:F1':ROTOWIRE_ADV},'unit_published_at_by_unit':{'EV:F1':'2026-12-31T16:59:00Z'}}
        d=lambda rows:{'skaters':{'1':{'lineup_observations':rows}}}
        self.assertEqual(restore_current_lineup_observations(d([dict(o,game_id='8'),dict(o,team='C'),dict(o,published_at='2026-12-31T19:01:00Z')]),ledger,[p]),[])
        self.assertEqual(p['projected_units'],[])
        got=restore_current_lineup_observations(d([o]),ledger,[p])
        self.assertEqual(p['projected_units'],['EV:F1'])
        self.assertEqual(got[0]['unit'],'EV:F1')
        self.assertEqual(restore_current_lineup_observations(d([o]),ledger,[p]),[])

if __name__=='__main__': unittest.main()
