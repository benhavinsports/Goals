import unittest
from copy import deepcopy
from unrestricted.decision_audit import audit_decisions

def fixture():
    games, trace, players = [], {f"G{i}":{"records":[]} for i in range(11)}, []
    for i in (1,2):
        g,p,t,goalie = str(i),str(i+10),str(i+20),str(i+30)
        games.append({"game_id":g,"home_team":t,"away_goalie":goalie,"home_skater_ids":[p]})
        trace["G0"]["records"].append({"game_id":g,"attacking_side":"home","target_goalie":goalie})
        trace["G1"]["records"].append({"game_id":g,"team":t,"eligible_player_ids":[p]})
        player = {"game_id":g,"player_id":p}
        players.append(player)
        for gate in range(2,9):
            row = dict(player, decision="PASS",advanced=True)
            if gate == 3:
                row.update(hand_position_bucket="L-F",target_goalie_credited_goals_by_hand_position={"L-F":1})
            if gate == 4:
                row["aligned_mechanisms"]=[{"action":"wrist","target":"glove"}]
            trace[f"G{gate}"]["records"].append(row)
    pairs = [[p["game_id"],p["player_id"]] for p in players]
    trace["G9"]["records"]=[{"evaluated":pairs,"candidate_profiles":players,"matchup_survivors":pairs,"selected":pairs}]
    trace["G10"]["records"]=[{"player_ids":[p["player_id"] for p in players]}]
    return {"gate_trace":trace,"core":players}, {"games":games}

class DecisionAuditTests(unittest.TestCase):
    def test_complete_two_game_trace(self):
        result, ledger = fixture()
        before = deepcopy(result)
        self.assertEqual(audit_decisions(result,ledger,[])["status"],"TRACE_CHECKS_PASS")
        self.assertEqual(result,before)
    def test_dropped_candidate(self):
        result, ledger = fixture()
        result["gate_trace"]["G6"]["records"].pop()
        findings = audit_decisions(result,ledger,[])["findings"]
        self.assertIn("candidate_handoff_mismatch",[f["code"] for f in findings])
    def test_missing_publication(self):
        result, ledger = fixture()
        result["core"]=[]
        findings = audit_decisions(result,ledger,[])["findings"]
        self.assertIn("core_differs_from_g9_selection",[f["code"] for f in findings])
        self.assertIn("resolved_matchups_not_published",[f["code"] for f in findings])
    def test_ledger_conflict(self):
        result, ledger = fixture()
        row = result["gate_trace"]["G3"]["records"][0]
        row.update(decision="ELIMINATED",advanced=False,saved_permanent_ledger_hand_position_counts={"L-F":2})
        self.assertIn("elimination_conflicts_with_saved_ledger_bucket",[f["code"] for f in audit_decisions(result,ledger,[])["findings"]])
