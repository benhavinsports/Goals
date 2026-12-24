import copy
import unittest
from pathlib import Path
from nhl_true_blender_engine.player_ledger_snapshot_review import load_live, enrich_live, load, key
from unrestricted.ledger_handoff import published_card_archetype_evidence

class LiveReviewTest(unittest.TestCase):
    def setUp(self):
        self.index = load_live(as_of="2026-12-25T00:00:00Z")
        self.k, self.review = next(iter(self.index.items()))
        self.field = self.review["fields"]["shooterArchetype"]
        self.row = {f:self.review[f] for f in ("gameId","eventId","shooterId","goalieId","date","period","timeInPeriod","officialShotType")}
        self.row.update(source=f"https://api-web.nhle.com/v1/gamecenter/{self.k[0]}/play-by-play",emptyNet=False,
                        clip=self.field["source"] if self.field["type"]=="official_clip" else None,
                        published_at="2026-12-20T06:00:00Z")
    def test_frozen_unchanged_and_live_cutoff(self):
        self.assertEqual(len(load()),1411)
        self.assertEqual(len(self.index),66)
        self.assertFalse(load_live(as_of="2026-12-23T23:59:59Z"))
    def test_exact_row_and_timestamp(self):
        old=copy.deepcopy(self.row)
        enrich_live(self.row,self.index)
        self.assertEqual(self.row["shooterArchetype"],self.field["value"])
        self.assertEqual(self.row["shooterArchetypePublishedAt"],self.review["review_published_at"])
        self.assertEqual({k:v for k,v in self.row.items() if k not in ("shooterArchetype","shooterArchetypeSource","shooterArchetypePublishedAt")},old)
        enrich_live(self.row,self.index)
        self.assertEqual(self.row["published_at"],old["published_at"])
    def test_conflicts_and_wrong_event_do_not_apply(self):
        for changes in ({"goalieId":999},{"timeInPeriod":"00:00"},{"officialShotType":"other"},{"field_reviews":[{"field":"shooterArchetype","resolved":False}]},{"shooterArchetype":"other","shooterArchetypeSource":"https://www.nhl.com/news/existing"}):
            row=dict(self.row,**changes); before=copy.deepcopy(row)
            enrich_live(row,self.index);self.assertEqual(row,before)
    def test_no_hindsight_in_direct_card_reader(self):
        enrich_live(self.row,self.index)
        card={"player_id":self.k[2],"official_goal_events":[self.row],"joined_goal_events":[self.row]}
        self.assertFalse(published_card_archetype_evidence(card,"skaters","20262027","2026-12-23T23:59:59Z"))
        out=published_card_archetype_evidence(card,"skaters","20262027","2026-12-25T00:00:00Z")
        self.assertEqual(len(out),1)
        self.assertEqual(out[0]["published_at"],self.review["review_published_at"])

if __name__=="__main__": unittest.main()
