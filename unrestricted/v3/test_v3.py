"""Synthetic orchestration tests only; not predictive backtests."""
import unittest
from unrestricted.v3.v3 import run, grade

class Stub:
    def __init__(self): self.calls=[]
    def scoring_environment(self,g):
        self.calls.append(("G0",g["game_id"]))
        return {"evidence_count":len(g["evidence"])}
    def individual_identification(self,g,env):
        self.calls.append(("G1",g["game_id"]))
        return {"player_id":g["eligible_players"][0]["player_id"]} if g["eligible_players"] else None
    def core_selection(self,survivors,size):
        self.calls.append(("G2",[x["game_id"] for x in survivors]))
        return {"game_ids":[x["game_id"] for x in survivors[-size:]]}

def packet(i,eligible=True,start="2026-11-28T22:00:00Z"):
    return {"game_id":str(i),"start_utc":start,
        "eligible_players":[{"player_id":str(i)}] if eligible else [],
        "evidence":[{"source":"test","published_at":"2026-11-28T12:00:00Z"},
                    {"source":"test","published_at":"2026-11-28T23:00:00Z"}]}
class Tests(unittest.TestCase):
    def test_full_slate_and_order(self):
        r=Stub(); card=run([packet(i) for i in range(5)],r,"2026-11-28T20:00:00Z")
        self.assertEqual([x[0] for x in r.calls],["G0"]*5+["G1"]*5+["G2"])
        self.assertEqual(r.calls[-1][1],["0","1","2","3","4"])
        self.assertEqual([x["game_id"] for x in card["core"]],["2","3","4"])
        self.assertTrue(all(x["finding"]["evidence_count"]==1 for x in card["G0"]))
        self.assertEqual(grade(card,{"2":["2"],"3":["3"],"4":["4"]})["grade"],"WIN")
        self.assertEqual(grade(card,{"2":["2"],"3":["3"]})["grade"],"LOSS")
    def test_missing_matchup_does_not_block(self):
        card=run([packet(0,False),packet(1),packet(2),packet(3)],Stub(),"2026-11-28T20:00:00Z")
        self.assertTrue(card["complete"])
        self.assertEqual(len(card["omissions"]),1)
    def test_freeze_and_short_card(self):
        card=run([packet(0,start="2026-11-28T19:00:00Z"),packet(1)],Stub(),"2026-11-28T20:00:00Z")
        self.assertFalse(card["complete"])
        self.assertEqual(grade(card,{"1":["1"]})["grade"],"LOSS")
    def test_g2_cannot_reselect(self):
        r=Stub(); r.core_selection=lambda s,n:{"game_ids":["absent"]}
        with self.assertRaises(ValueError): run([packet(1)],r,"2026-11-28T20:00:00Z")
if __name__=="__main__": unittest.main()
