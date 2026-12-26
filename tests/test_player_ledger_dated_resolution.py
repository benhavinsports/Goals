"""Exact dated field-review regression using the archived NHL event identity."""
import copy,json,pathlib,unittest
from datetime import datetime,timedelta
from nhl_true_blender_engine.player_ledger import build
from nhl_true_blender_engine.player_ledger_resolutions import load_resolutions
from nhl_true_blender_engine.player_ledger_snapshot_review import load_live_all
from scripts.audit_public_ledger import audit
from unrestricted.ledger_handoff import published_card_archetype_evidence

ROOT=pathlib.Path(__file__).resolve().parents[1]
DATE=(datetime.fromisoformat(json.loads((ROOT/'data/ledger-dated-field-resolutions.json').read_text())['resolutions'][0]['published_at'].replace('Z','+00:00'))+timedelta(minutes=1)).isoformat()
OLD='2026-12-22T23:00:00Z'

class ResolutionTests(unittest.TestCase):
 def setUp(self):
  self.r=load_resolutions(as_of=DATE)[0]
  self.k=tuple(self.r['key'])
  g,e,s,goalie=self.k
  self.index=load_live_all(as_of=DATE)
  register=json.loads((ROOT/'data/ledger-dec14-conflict-register.json').read_text())
  register['results']=[r for r in register['results'] if r['event_id']==f'nhl:game:{g}:event:{e}']
  register['coverage']['disputes_reviewed']=len(register['results'])
  register['coverage']['disputes_remaining']=2
  self.conflicts={'registers':[register]}
  ev=self.index[self.k]
  self.event={**{f:ev[f] for f in ('gameId','eventId','shooterId','goalieId','date','period','timeInPeriod','officialShotType')},
              'source':f'https://api-web.nhle.com/v1/gamecenter/{g}/play-by-play','emptyNet':False,
              'shooterPosition':'D','shooterHandedness':'L',
              'finishingAction':'wrist','ledgerFinishSource':self.r['source']}
  self.official={'players':{s:{'firstName':{'default':'Olen'},'lastName':{'default':'Zellweger'},'positionCode':'D'},
              goalie:{'firstName':{'default':'Jacob'},'lastName':{'default':'Fowler'},'positionCode':'G'}},
              'hands':{},'skaters':{s:[self.event]},'goalies':{goalie:[self.event]},
              'coverage':{'season':'20262027','credited_goals':1},'live_snapshot_review':self.index,
              'dated_resolutions':[self.r]}
 def build(self):
  return build({}, {}, {}, {},copy.deepcopy(self.official),{},self.conflicts)
 def test_exact_resolution_both_views_and_cutoffs(self):
  d=self.build()
  self.assertEqual(d['counts']['open_field_conflicts'],1)
  self.assertEqual(d['field_review_summary']['original_registers'][0]['open'],2)
  self.assertEqual(audit(d,self.conflicts,[self.r],self.index)['technical_integrity'],'pass')
  for role,pid in (('skaters',self.k[2]),('goalies',self.k[3])):
   c=d[role][pid]
   self.assertEqual(published_card_archetype_evidence(c,role,'20262027',OLD),[])
   self.assertEqual([v['shooterArchetype'] for v in published_card_archetype_evidence(c,role,'20262027',DATE)],['point_shooter_through_traffic'])
   for view in ('official_goal_events','joined_goal_events'):
    row=c[view][0]
    self.assertEqual(row['shooterArchetypePublishedAt'],self.r['published_at'])
    self.assertEqual([v['field'] for v in row['field_conflicts']],['finishingAction'])
    self.assertEqual(row['finishingAction'],'wrist')
 def test_forged_mirror_rejected(self):
  d=self.build()
  d['goalies'][self.k[3]]['joined_goal_events'][0]['shooterArchetype']='net_front_redirector'
  self.assertEqual(audit(d,self.conflicts,[self.r],self.index)['technical_integrity'],'fail')
 def test_mismatched_prior_receipt_fails_closed(self):
  self.official['dated_resolutions'][0]={**self.r,'prior_review_sha256':'0'*64}
  with self.assertRaisesRegex(ValueError,'exact source/claim guard'):self.build()
 def test_repeat_with_existing_fact(self):
  self.event.update(shooterArchetype=self.r['replacement_value'],shooterArchetypeSource=self.r['source'])
  self.assertEqual(self.build()['counts']['open_field_conflicts'],1)

if __name__=='__main__':unittest.main()
