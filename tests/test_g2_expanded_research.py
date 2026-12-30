import unittest
from unrestricted.g2_expanded_research import expand
from unrestricted.g2_archetype import classify

def goal(pid, event, lane=None, style=None):
    row={"gameId":"old"+str(event),"eventId":str(event),"shooterId":pid,
         "goalieId":"g","credited":True,"emptyNet":False,"date":"2026-10-01","source":"https://example.org/pbp"}
    if style:
        row.update(shooterArchetype=style,shooterArchetypeSource="https://example.org/recap")
    if lane:
        row.update(edgeArea=lane,edgeAreaSource="https://example.org/recap")
    return row

class G2Expansion(unittest.TestCase):
    def test_all_unresolved_players_researched_not_only_first(self):
        capture={"date":"2026-12-10","historicalOfficialPbpEvents":[goal("a",1,"high_slot","receiver"),goal("a",2,"high_slot","receiver")],"historical_goal_annotations":[]}
        roster=[{"player_id":p,"game_id":"g"} for p in ("a","b","c")]
        seen=[]
        def collect(rows,events,day,season_offset):
            seen.extend(p["player_id"] for p in rows)
            self.assertEqual(season_offset,1)
            return [goal("b",3,"high_slot","carrier"),goal("b",4,"high_slot","carrier")],[],{}
        result=expand(capture,roster,{"g":"high_slot"},collect=collect)
        self.assertEqual(seen,["b","c"])
        self.assertEqual(result["resolved_ids"],["a","b"])
        self.assertEqual(result["unresolved_ids"],["c"])
        self.assertEqual(result["evaluated_ids"],["a","b","c"])

    def test_bare_action_not_archetype(self):
        e=goal("a",1)
        e["officialShotType"]="wrist"
        self.assertEqual(classify([e],"high_slot")["decision"],"RESEARCH_REQUIRED")

    def test_edge_goal_origin_passes_without_recap_tag(self):
        profile={"source":"https://api-web.nhle.com/v1/edge/skater-shot-location-detail/a/now","areas":{"high_slot":{"goals":2,"sog":7,"source":"https://api-web.nhle.com/v1/edge/skater-shot-location-detail/a/now"}}}
        result=classify([goal("a",1)],"High Slot",profile)
        self.assertEqual(result["decision"],"PASS")
        self.assertEqual(result["own_goal_origin_count"],2)

    def test_complete_edge_profile_with_no_goal_in_target_lane_eliminates(self):
        profile={"source":"https://api-web.nhle.com/v1/edge/skater-shot-location-detail/a/now","areas":{"high_slot":{"goals":0,"sog":4}}}
        self.assertEqual(classify([goal("a",1)],"high_slot",profile)["decision"],"ELIMINATED")

    def test_missing_edge_profile_remains_research_required(self):
        self.assertEqual(classify([goal("a",1)],"high_slot",None)["decision"],"RESEARCH_REQUIRED")

    def test_complete_zero_goal_history_eliminates_not_pending(self):
        receipt={"collection_complete":True,"expected_goal_games":{}}
        self.assertEqual(classify([],"high_slot",None,receipt)["decision"],"ELIMINATED")

    def test_incomplete_zero_goal_history_remains_research_required(self):
        receipt={"collection_complete":False,"expected_goal_games":{}}
        self.assertEqual(classify([],"high_slot",None,receipt)["decision"],"RESEARCH_REQUIRED")

    def test_other_lane_does_not_pass(self):
        e=[goal("a",1,"crease","redirector"),goal("a",2,"crease","redirector")]
        self.assertNotEqual(classify(e,"high_slot")["decision"],"PASS")

if __name__=="__main__":
    unittest.main()

class CurrentSeasonExpansion(unittest.TestCase):
    def test_official_current_season_does_not_acquire_prior_season_on_lane_change(self):
        capture={"date":"2026-12-30","historicalOfficialPbpEvents":[goal("a",1,"high_slot","receiver")],"historical_goal_annotations":[]}
        roster=[{"player_id":p,"game_id":"g"} for p in ("a","b")]
        def forbidden(*args,**kwargs):
            self.fail("official DNA path must not add lane-dependent prior-season evidence")
        a=expand(capture,roster,{"g":"high_slot"},collect=forbidden,allow_prior_season=False)
        b=expand(capture,roster,{"g":"r_circle"},collect=forbidden,allow_prior_season=False)
        self.assertEqual(a["evaluated_ids"],["a","b"])
        self.assertEqual(a["evaluated_ids"],b["evaluated_ids"])
        self.assertEqual(a["passes"],[])
        self.assertEqual(b["passes"],[])
        self.assertEqual(len(capture["historicalOfficialPbpEvents"]),1)
