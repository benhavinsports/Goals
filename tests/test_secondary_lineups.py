import copy
import unittest
from unrestricted.secondary_lineups import parse_secondary,fill_missing_units,secondary_url,merge_after_primary_ledger

GAME={"game_id":"2026020650","date":"2027-01-01","away_team":"FLA","home_team":"NSH","start_utc":"2027-01-01T19:00:00Z","game_state":"FUT"}
OBS="2027-01-01T07:25:00Z"
def markup():
 def team(name, players, note=""):
  rows="".join(f'<th scope="rowgroup" class="lines-player"><strong>{n}</strong><small>{position} · Line 1{suffix}</small>{extra}</th>' for n,position,suffix,extra in players)
  return f'<section class="lines-team"><h2>{name}</h2><p>Projected lineup updated Dec 31, 8:04 AM ET</p><section class="lines-group"><h3>Line 1</h3>{rows}</section></section>'
 return ('<header class="lines-head"><h1>Florida Panthers at Nashville Predators</h1><p>Friday, January 1 · 2:00 PM ET</p></header>'+
 team("Florida Panthers",[("Alex One","LW"," / PP1 &amp; PP2",""),("Player Two","C","",""),("Player Three","RW","","")])+
 team("Nashville Predators",[("Player Four","LW","",""),("Player Five","C","","<small>Expected out</small>"),("Player Six","RW","","")])+ 
 '<section class="lines-team"><h2>Today’s Injury Report</h2></section>')

def player(id,name,units):
 return {"player_id":str(id),"player":name,"projected_units":units,"goalie":"xyz","availability":"UNVERIFIED","source":"RotoWire","confirmed":False,
 "unit_source_by_unit":{u:"RotoWire" for u in units},"unit_published_at_by_unit":{u:OBS for u in units}}
class SecondaryLineupTests(unittest.TestCase):
 def test_matchup_date_timestamp_and_injury(self):
  p=parse_secondary(markup(),GAME,OBS)
  self.assertEqual(p["FLA"]["units"]["EV:F1"],["Alex One","Player Two","Player Three"])
  self.assertEqual(p["FLA"]["published_at"],"2026-12-31T08:04:00-05:00")
  self.assertNotIn("EV:F1",p["NSH"]["units"])
  self.assertTrue(p["NSH"]["unavailable_units"])
 def test_wrong_matchup_date_and_postpuck(self):
  for html,game,obs in [(markup().replace("January 1","January 2"),GAME,OBS),(markup().replace("Florida Panthers at Nashville Predators","Florida Panthers at Philadelphia Flyers"),GAME,OBS),(markup(),GAME,"2027-01-01T19:00:00Z"),(markup().replace("Dec 31, 8:04 AM ET","Jan 1, 8:04 AM ET"),GAME,OBS)]:
   with self.assertRaises(ValueError):parse_secondary(html,game,obs)
 def test_only_add_missing_and_alias_unique(self):
  src=parse_secondary(markup(),GAME,OBS)["FLA"]
  rows=[player(1,"Alexander One",["PP:PP1"]),player(2,"Player Two",["EV:F1"]),player(3,"Player Three",[])]
  old=copy.deepcopy(rows);added,held=fill_missing_units(rows,src)
  self.assertEqual(len(added),2);self.assertEqual(held,[])
  for r,p in zip(rows,old):
   for k in ("goalie","availability","source","confirmed","player_id"):self.assertEqual(r[k],p[k])
   for u in p["projected_units"]:self.assertEqual(r["unit_source_by_unit"][u],"RotoWire")
  self.assertEqual(rows[0]["unit_secondary_receipts"]["EV:F1"]["source_player_name"],"Alex One")
  self.assertEqual(rows[2]["unit_secondary_receipts"]["EV:F1"]["source_sha256"],src["source_sha256"])
 def test_conflicting_primary_does_not_modify(self):
  src=parse_secondary(markup(),GAME,OBS)["FLA"]
  for rows in [[player(1,"Alexander One",["EV:F2"]),player(2,"Player Two",["EV:F1"]),player(3,"Player Three",[])],
               [player(1,"Alexander One",[]),player(2,"Player Two",["EV:F1"]),player(3,"Player Three",[]),player(4,"Different Four",["EV:F1"])] ,
               [player(1,"Alexander One",[]),player(2,"Player Two",["EV:F1"])]]:
   before=copy.deepcopy(rows);added,held=fill_missing_units(rows,src)
   self.assertEqual(added,[]);self.assertTrue(held);self.assertEqual(rows,before)

 def test_ledger_primary_is_applied_before_secondary(self):
  src=parse_secondary(markup(),GAME,OBS)["FLA"];src["team"]="FLA"
  rows=[player(1,"Alexander One",[]),player(2,"Player Two",[]),player(3,"Player Three",[])]
  for p in rows:p.update(game_id=GAME["game_id"],team="FLA")
  fill_missing_units(rows,src)
  g={**GAME,"secondary_lineup_receipts":[src]}
  def restore():
   self.assertTrue(all(not p["projected_units"] for p in rows))
   rows[0]["projected_units"]=["EV:F2"]
   rows[0]["unit_source_by_unit"]={"EV:F2":"Ledger RotoWire"}
   rows[0]["unit_published_at_by_unit"]={"EV:F2":OBS}
   return [{"unit":"EV:F2"}]
  got=merge_after_primary_ledger({"as_of":OBS,"games":[g]},rows,restore)
  self.assertEqual(got,[{"unit":"EV:F2"}]);self.assertEqual(rows[0]["projected_units"],["EV:F2"])
  self.assertEqual(rows[1]["projected_units"],[]);self.assertEqual(src["assignments"],[])

if __name__=="__main__":unittest.main()
