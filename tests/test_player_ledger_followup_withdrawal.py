import copy,unittest
from datetime import datetime,timedelta
from pathlib import Path
from nhl_true_blender_engine.player_ledger_supersessions import load_corrections,apply_corrections
from nhl_true_blender_engine.player_ledger_snapshot_review import FIELDS,load_live_all
ROOT=Path(__file__).resolve().parents[1]/'data'
class FollowupWithdrawalTest(unittest.TestCase):
 def test_exact_later_source_only_and_historical_cutoff(self):
  k=("2026020117","877","8482166","8478872")
  idx=load_corrections(ROOT)
  original=idx[k];r=original['corrections'][0];later=r['later_withdrawal']
  past=(datetime.fromisoformat(later['published_at'])-timedelta(seconds=1)).isoformat()
  historical=load_corrections(ROOT,as_of=past)
  self.assertNotIn('later_withdrawal',historical[k]['corrections'][0])
  self.assertIsNone(historical[k]['corrections'][0]['replacement'])
  row={f:original[f] for f in ("gameId","eventId","shooterId","goalieId","date","period","timeInPeriod","officialShotType")}
  row.update(source=f"https://api-web.nhle.com/v1/gamecenter/{k[0]}/play-by-play",emptyNet=False,clip=r["source"],finishingAction=later["prior_value"],ledgerFinishSource=later["prior_sources"][0])
  prior=copy.deepcopy(row);apply_corrections(prior,historical);self.assertEqual(prior,row)
  other=copy.deepcopy(row);other['ledgerFinishSource']='https://www.nhl.com/news/unrelated';apply_corrections(other,idx);self.assertEqual(other['finishingAction'],'wrist')
  wrong=copy.deepcopy(row);wrong['goalieId']='0';before=copy.deepcopy(wrong);apply_corrections(wrong,idx);self.assertEqual(wrong,before)
  apply_corrections(row,idx);self.assertNotIn('finishingAction',row);self.assertNotIn('ledgerFinishSource',row);self.assertEqual(row['officialShotType'],'snap')
  marker=row['ledgerFieldSupersessions']['finishingAction'];self.assertEqual(marker['published_at'],later['published_at']);self.assertEqual(marker['earlier_withdrawal']['prior_value'],'deflection')
  before=copy.deepcopy(row);apply_corrections(row,idx);self.assertEqual(row,before)
  self.assertNotIn('finishingAction',load_live_all(ROOT).get(k,{}).get('fields',{}))
if __name__=='__main__':unittest.main()
