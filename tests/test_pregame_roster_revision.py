from copy import deepcopy
from datetime import datetime
import unittest
import base64,hashlib
from unrestricted.official_playing_roster import parse_playing_roster
from unrestricted.card_storage import reviewed_pregame_roster_revision

class DressedRoster(unittest.TestCase):
    def setUp(self):
        self.g={"date":"2027-01-01","game_id":"2026020654","start_utc":"2027-01-01T23:00:00Z","game_state":"PRE","away_team":"MIN","home_team":"PIT"}
        self.catalog={}
        self.roster_html='<img src="logocmin.gif"><img src="logocpit.gif">Game 0654 January 1, 2027'
        for team,offset in [('MIN',100),('PIT',200)]:
            catalog={"forwards":[],"defensemen":[],"goalies":[]}
            for i in range(20):
                name=f"{team} Player{i}"
                pos="C" if i<18 else "G"
                self.roster_html+=f'<tr><td>{i+1}</td><td>{pos}</td><td>{name}</td></tr>'
                catalog["forwards" if i<18 else "goalies"].append({"id":offset+i,"firstName":{"default":team},"lastName":{"default":f"Player{i}"}})
            self.catalog[team]=catalog
        self.roster_html+='<tr id="Scratches"></tr>'
    def test_full_exact_dressed_roster(self):
        result=parse_playing_roster(self.roster_html.encode(),self.g,self.catalog,"2027-01-01T22:46:22Z")
        self.assertEqual(len(result["teams"]["PIT"]["dressed_skater_ids"]),18)
        self.assertEqual(result["source"],"https://www.nhl.com/scores/htmlreports/20262027/RO020654.HTM")
    def test_preliminary_and_wrong_date_are_not_confirmed(self):
        for page in [self.roster_html.replace('<tr id="Scratches"></tr>',''),
                     self.roster_html.replace("January 1","January 2"),
                     self.roster_html.replace("PIT Player12","PIT Missing")]:
            with self.assertRaises(ValueError):parse_playing_roster(page.encode(),self.g,self.catalog,"2027-01-01T22:46:22Z")
    def test_late_roster_rejected(self):
        with self.assertRaises(ValueError):parse_playing_roster(self.roster_html.encode(),self.g,self.catalog,"2027-01-01T23:00:00Z")

class ScratchRevision(unittest.TestCase):
    def setUp(self):
        self.gid="2026020654";self.other="2026020651";self.slate_date="2027-01-01"
        self.issued=datetime.fromisoformat("2027-01-01T22:48:00+00:00")
        self.card={"date":self.slate_date,"verified":True,"certified":True,"as_of":"2027-01-01T17:32:13Z","run_id":"original","input_sha256":"old",
            "games":[{"game_id":self.gid,"start_utc":"2027-01-01T23:00:00Z"},{"game_id":self.other,"start_utc":"2027-01-01T20:00:00Z"}],
            "core":[{"game_id":self.gid,"player_id":"999","team":"PIT"},{"game_id":self.other,"player_id":"888","team":"BOS"}]}
        pid="200"
        self.receipt={"game_id":self.gid,"date":self.slate_date,"status":"OFFICIAL_DRESSED_COMPLETE","source":"https://www.nhl.com/scores/htmlreports/20262027/RO020654.HTM","observed_at":"2027-01-01T22:46:22Z","source_sha256":hashlib.sha256(b"test roster body").hexdigest(),"source_payload_base64":base64.b64encode(b"test roster body").decode(),
          "teams":{team:{"dressed_skater_ids":[str(i) for i in range(offset,offset+18)],"dressed_goalie_ids":[str(offset+18),str(offset+19)]} for team,offset in [("MIN",100),("PIT",200)]}}
        self.native={"engine":"unrestricted-g0-g10","stage":"projected","pregame":True,"date":self.slate_date,"as_of":"2027-01-01T22:47:00Z",
          "run_id":"native","input_sha256":"new","native_artifact_receipt":{"fixture":True},"source_commit":"source","source_workflow_run_id":"run",
          "goal_scorer_dna_receipt":{"evaluated":True},"games":[self.card["games"][0]],
          "official_input_capture":{"scheduled_game_ids":[self.gid],"frozen_game_ids":[self.other],"lineup_source_receipts":[{"game_id":self.gid,"home_team":"PIT","away_team":"MIN","official_playing_roster_receipt":self.receipt}]},
          "gate_trace":{f"G{i}":{"responsibility":str(i),"records":[]} for i in range(11)},
          "evaluated":[{"game_id":self.gid,"player_id":pid,"team":"PIT","goalie":"118","pool_complete":True}],
          "blocking_errors":[{"gate":"G9","reason":"Frozen slate or invalid slate/selected matchup evidence"}]}
        self.native["gate_trace"]["G0"]["records"]=[{"game_id":self.gid,"attacking_side":"home","target_goalie":"118"}]
        self.native["gate_trace"]["G1"]["records"]=[{"game_id":self.gid,"team":"PIT","complete":True,"eligible_player_ids":self.receipt["teams"]["PIT"]["dressed_skater_ids"][:]}]
        self.native["gate_trace"]["G8"]["records"]=[{"game_id":self.gid,"player_id":pid,"advanced":True}]
        self.native["gate_trace"]["G9"]["records"]=[{"five_approaches":{"matchup_decisions":[{"game_id":self.gid,"leaders":[pid]}]}}]
    def test_exact_revision_preserves_frozen_leg_and_prior(self):
        prior=deepcopy(self.card)
        r=reviewed_pregame_roster_revision(self.card,self.native,issued=self.issued)
        self.assertEqual([p["player_id"] for p in r["core"]],["200","888"])
        self.assertEqual(r["revision_gate10"]["player_ids"],["200","888"])
        self.assertEqual(self.card,prior)
    def test_post_puck_and_tied_matchup_rejected(self):
        self.assertIsNone(reviewed_pregame_roster_revision(self.card,self.native,issued=datetime.fromisoformat("2027-01-01T23:00:00+00:00")))
        self.native["gate_trace"]["G9"]["records"][0]["five_approaches"]["matchup_decisions"][0]["leaders"].append("201")
        self.assertIsNone(reviewed_pregame_roster_revision(self.card,self.native,issued=self.issued))
    def test_untimely_source_and_incomplete_census_rejected(self):
        self.receipt["observed_at"]="2027-01-01T23:01:00Z"
        self.assertIsNone(reviewed_pregame_roster_revision(self.card,self.native,issued=self.issued))
        self.receipt["observed_at"]="2027-01-01T22:46:22Z"
        self.native["gate_trace"]["G1"]["records"][0]["eligible_player_ids"].pop()
        self.assertIsNone(reviewed_pregame_roster_revision(self.card,self.native,issued=self.issued))

class ConfirmedGoalieRevision(ScratchRevision):
    def setUp(self):
        super().setUp()
        # The earlier leg is dressed; only target starter changes.
        self.card["core"][0].update(player_id="201",goalie="119")
        self.card["official_input_capture"]={"lineup_source_receipts":[{"game_id":self.gid,"home_team":"PIT","away_team":"MIN","home_goalie":"219","away_goalie":"119"}]}
        self.lineup=self.native["official_input_capture"]["lineup_source_receipts"][0]
        self.q={"game_id":self.gid,"date":self.slate_date,"team":"MIN","goalie_id":"118","goalie_name":"Confirmed Goalie","status":"CONFIRMED",
                "source":"https://www.rotowire.com/hockey/nhl-lineups.php","source_sha256":hashlib.sha256(b"dated RotoWire source").hexdigest(),"observed_at":"2027-01-01T22:46:22Z"}
        self.lineup.update(away_goalie="118",home_goalie="219",away_goalie_status="CONFIRMED",goalie_confirmation_receipts={"MIN":self.q})
    def test_goalie_changes_with_player_still_dressed(self):
        prior=deepcopy(self.card)
        r=reviewed_pregame_roster_revision(self.card,self.native,issued=self.issued)
        self.assertEqual([p["player_id"] for p in r["core"]],["200","888"])
        self.assertEqual(r["card_revision"]["gate_changing_evidence"][0]["confirmed_goalie_changes"][0]["confirmed_goalie_id"],"118")
        self.assertEqual(r["official_input_capture"]["lineup_source_receipts"][0]["away_goalie"],"118")
        self.assertEqual(self.card,prior)
    def test_same_player_can_reconfirm_route(self):
        self.card["core"][0]["player_id"]="200"
        r=reviewed_pregame_roster_revision(self.card,self.native,issued=self.issued)
        self.assertIsNotNone(r)
        self.assertFalse(r["card_revision"]["selection_changed"])
        self.assertEqual(r["core"][0]["goalie"],"118")
    def test_unconfirmed_or_missing_dressed_goalie_cannot_revise(self):
        self.q["status"]="EXPECTED"
        self.assertIsNone(reviewed_pregame_roster_revision(self.card,self.native,issued=self.issued))
        self.q["status"]="CONFIRMED"
        self.receipt["teams"]["MIN"]["dressed_goalie_ids"]=["117","119"]
        self.assertIsNone(reviewed_pregame_roster_revision(self.card,self.native,issued=self.issued))
    def test_goalie_receipt_wrong_date_stale_or_missing_hash_rejected(self):
        for key,value in [("date","2027-01-02"),("observed_at","2027-01-01T17:00:00Z"),("source_sha256","bad")]:
            saved=self.q[key];self.q[key]=value
            self.assertIsNone(reviewed_pregame_roster_revision(self.card,self.native,issued=self.issued))
            self.q[key]=saved
    def test_already_revised_goalie_does_not_trigger_again(self):
        self.card["core"][0]["goalie"]="118"
        self.card["official_input_capture"]["lineup_source_receipts"][0]["away_goalie"]="118"
        self.assertIsNone(reviewed_pregame_roster_revision(self.card,self.native,issued=self.issued))
