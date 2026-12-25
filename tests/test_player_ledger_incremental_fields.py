import copy
import json
import unittest
from datetime import datetime,timedelta
from pathlib import Path
from nhl_true_blender_engine.player_ledger_snapshot_review import load_live_all,load_live,enrich_live,FIELDS
from nhl_true_blender_engine.player_ledger import preserve_unchanged_scouting_timestamps
from unrestricted.ledger_handoff import available_review_fields,ledgers_by_id
from unrestricted.goal_scorer_dna import published_routes
ROOT=Path(__file__).resolve().parents[1]/"data"
class FieldReviewTest(unittest.TestCase):
    def test_independent_field_dates_and_mirrors(self):
        p=ROOT/"ledger-reviewed-live-evidence-2026-12-25-fields.json"
        batch=load_live(p)
        stamp=next(iter(batch.values()))["review_published_at"]
        earlier=(datetime.fromisoformat(stamp)-timedelta(seconds=1)).isoformat()
        previous=load_live_all(ROOT,as_of=earlier)
        current=load_live_all(ROOT,as_of=stamp)
        self.assertEqual(sum(len(r["fields"]) for r in batch.values()),166)
        for k,r in batch.items():
            row={f:r[f] for f in ("gameId","eventId","shooterId","goalieId","date","period","timeInPeriod","officialShotType")}
            row.update(source=f"https://api-web.nhle.com/v1/gamecenter/{k[0]}/play-by-play",emptyNet=False,published_at="2026-12-24T00:00:00Z")
            clip=next((x["source"] for x in r["fields"].values() if x["type"]=="official_clip"),None)
            row["clip"]=clip
            before=copy.deepcopy(row)
            enrich_live(row,current)
            for field,receipt in r["fields"].items():
                self.assertEqual(row[field],receipt["value"])
                self.assertEqual(row[field+"PublishedAt"],stamp)
                self.assertNotIn(field,available_review_fields(row,earlier))
                self.assertEqual(available_review_fields(row,stamp)[field],receipt["value"])
                self.assertTrue(all(field not in x for x in ledgers_by_id({},{"skaters":{k[2]:{"goals":[row]}}},earlier)[k]))
                route=list(published_routes({"verified_goal_event_ledger":[row]},datetime.fromisoformat(earlier),"2026-12-26",set()))[0]
                self.assertFalse(route.get(field))
            if k in previous:
                self.assertEqual(current[k]["review_field_publications"]["shooterArchetype"],previous[k]["review_published_at"])
            for field,receipt in r["fields"].items():
                self.assertEqual(row.get(FIELDS[field]),receipt["source"])
            enrich_live(row,current)
            self.assertEqual(row["published_at"],before["published_at"])
    def test_timestamp_preservation_only_identical_full_rows(self):
        row={"gameId":"g","eventId":1,"shooterId":"s","goalieId":"q","date":"2026-12-20","published_at":"2026-12-25T10:00:00Z","source":"https://example.com"}
        old={"generated_at":"2026-12-25T10:30:00Z","skaters":{"s":{"scouting":{"goals":[row]}}}}
        new={**row,"published_at":"2026-12-25T11:00:00Z"}
        sc={"skaters":{"s":{"goals":[new]}}}
        self.assertEqual(len(preserve_unchanged_scouting_timestamps(old,sc,"2026-12-25T11:01:00Z")),1)
        self.assertEqual(new,row)
        changed={**row,"published_at":"2026-12-25T11:00:00Z","edgeArea":"crease"}
        self.assertFalse(preserve_unchanged_scouting_timestamps(old,{"skaters":{"s":{"goals":[changed]}}},"2026-12-25T11:01:00Z"))
        self.assertEqual(changed["published_at"],"2026-12-25T11:00:00Z")
if __name__=="__main__":unittest.main()
