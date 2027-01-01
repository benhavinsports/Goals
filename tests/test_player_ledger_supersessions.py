import copy,json,unittest
from datetime import datetime,timedelta
from pathlib import Path
from nhl_true_blender_engine.player_ledger_supersessions import load_corrections,apply_corrections
from nhl_true_blender_engine.player_ledger_snapshot_review import FIELDS
from unrestricted.ledger_handoff import ledgers_by_id,available_review_fields,enrich_official_goal_events
ROOT=Path(__file__).resolve().parents[1]/"data"
class SupersessionTest(unittest.TestCase):
    def test_exact_actor_value_and_source(self):
        rows=load_corrections(ROOT)
        self.assertEqual(sum(len(r['corrections']) for r in rows.values()),56)
        self.assertEqual(sum(len(r['corrections']) for r in load_corrections(ROOT,as_of='2026-12-31T23:59:59Z').values()),51)
        stamp=next(iter(rows.values()))['published_at']
        prior=(datetime.fromisoformat(stamp)-timedelta(seconds=1)).isoformat()
        self.assertFalse(load_corrections(ROOT,as_of=prior))
        for k,review in rows.items():
            stamp=review['published_at']
            prior=(datetime.fromisoformat(stamp)-timedelta(seconds=1)).isoformat()
            self.assertNotIn(k,load_corrections(ROOT,as_of=prior))
            row={f:review[f] for f in ("gameId","eventId","shooterId","goalieId","date","period","timeInPeriod","officialShotType")}
            row.update(source=f"https://api-web.nhle.com/v1/gamecenter/{k[0]}/play-by-play",emptyNet=False,clip=review["corrections"][0]["source"],published_at="2026-12-24T00:00:00Z")
            for r in review['corrections']:
                row[r['field']]=r['prior_value'];row[FIELDS[r['field']]]=r['prior_sources'][0]
            original=copy.deepcopy(row)
            for wrong in ({"goalieId":999},{"timeInPeriod":"00:00"},{"officialShotType":"wrong"}):
                x={**row,**wrong};before=copy.deepcopy(x);apply_corrections(x,rows);self.assertEqual(before,x)
            apply_corrections(row,rows)
            for r in review["corrections"]:
                f=r["field"]
                self.assertEqual(row.get(f),r["replacement"])
                self.assertEqual(row["ledgerFieldSupersessions"][f]["prior_value"],r["prior_value"])
                self.assertEqual(row.get("officialShotType"),original["officialShotType"])
                self.assertFalse(available_review_fields(row,prior).get(f))
                self.assertNotIn(f,available_review_fields(row,prior).get("ledgerFieldSupersessions",{}))
                blocked={**original,FIELDS[f]:"https://www.nhl.com/news/independent-unreviewed-receipt"}
                apply_corrections(blocked,rows)
                self.assertEqual(blocked[f],r['prior_value'])
                raw=copy.deepcopy(original)
                copy1=ledgers_by_id({},{"skaters":{k[2]:{"goals":[raw]}}},stamp)[k][0]
                self.assertEqual(copy1.get(f),r["replacement"])
                self.assertEqual(raw,original)
                copy2=ledgers_by_id({},{"skaters":{k[2]:{"goals":[raw]}}},prior)[k][0]
                self.assertEqual(copy2.get(f),r["prior_value"])
            # This is the actual official-event annotation consumer, not a gate mock.
            corrected,_=enrich_official_goal_events([original],stamp)
            for r in review['corrections']:
                self.assertEqual(corrected[0].get(r['field']),r['replacement'])
    def test_legacy_profile_adapter_preserves_original_archive(self):
        from unrestricted.run_from_nhl import published_player_card_inputs
        idx=load_corrections(ROOT)
        k,r=next((k,r) for k,r in idx.items() if any(x["field"]=="edgeArea" and x.get("replacement") for x in r["corrections"]))
        v=next(x for x in r["corrections"] if x["field"]=="edgeArea")
        stamp=r["published_at"]
        old_stamp=(datetime.fromisoformat(stamp)-timedelta(seconds=1)).isoformat()
        raw={"game_id":k[0],"event_id":k[1],"shooter_id":k[2],"goalie_id":k[3],"date":r["date"],"target_lane":v["prior_value"],"source":v["prior_sources"][0]}
        doc={"as_of":old_stamp,"date":"2026-12-25","official_season_coverage":{"season":"20262027"},"skaters":{k[2]:{"player_id":k[2],"permanent":{"goal_events":[raw]}}},"goalies":{}}
        original=copy.deepcopy(doc)
        restored,_=published_player_card_inputs(doc,stamp,"2026-12-26")
        rec=restored["skaters"][k[2]]["goal_events"][0]
        self.assertEqual(rec["target_lane"],v["replacement"])
        self.assertEqual(rec["edgeAreaSource"],v["source"])
        self.assertEqual(doc,original)
        historical,_=published_player_card_inputs(doc,old_stamp,"2026-12-25")
        self.assertEqual(historical["skaters"][k[2]]["goal_events"][0],raw)
    def test_idempotency(self):
        idx=load_corrections(ROOT);k,r=next(iter(idx.items()))
        row={f:r[f] for f in ("gameId","eventId","shooterId","goalieId","date","period","timeInPeriod","officialShotType")}
        row.update(source=f"https://api-web.nhle.com/v1/gamecenter/{k[0]}/play-by-play",emptyNet=False,clip=r["corrections"][0]["source"])
        apply_corrections(row,idx);prior=copy.deepcopy(row);apply_corrections(row,idx);self.assertEqual(prior,row)
if __name__=="__main__":unittest.main()
