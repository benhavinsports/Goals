"""Regression for stale scouting credit overriding the official scorer."""
import unittest
from nhl_true_blender_engine.player_ledger import attach_matching_mirror_receipt, build

class LedgerIdentityJoinTest(unittest.TestCase):
    def test_official_goal_never_gets_joined_to_a_stale_scorer_or_goalie(self):
        credited = dict(gameId="2026020509", eventId=76, shooterId=8482874, goalieId=8480313,
                        shooterName="Jacob Melanson", date="2026-12-10", period=1,
                        timeInPeriod="02:17", emptyNet=False, officialShotType="tip-in")
        wrong_scorer = dict(credited, shooterId=8483570, edgeArea="r_point")
        wrong_clock = dict(credited, timeInPeriod="03:17", goalieTarget="glove_side")
        valid = {"gameId": credited["gameId"], "eventId": credited["eventId"],
                 "shooterId": 8482874, "goalieId": 8480313, "date": "2026-12-10",
                 "goalieTarget": "five_hole", "source": "https://www.nhl.com/news/recap"}
        official = {"skaters": {"8482874": [credited]}, "goalies": {"8480313": [credited]}}
        permanent = {"skaters": {"8482874": {"name": "Jacob Melanson"}, "8483570": {"name": "Ben Meyers"}},
                     "goalies": {"8480313": {"name": "Logan Thompson"}}}
        unknown_scorer = {k: v for k, v in wrong_scorer.items() if k != "shooterId"}
        scouting = {"skaters": {"8483570": {"goals": [wrong_scorer, unknown_scorer]}},
                    "goalies": {"8480313": {"concessions": [wrong_scorer, wrong_clock]}}}
        out = build(permanent, {}, scouting, {"annotations": [wrong_scorer, valid]}, official)
        shooter = out["skaters"]["8482874"]["joined_goal_events"][0]
        goalie = out["goalies"]["8480313"]["joined_goal_events"][0]
        self.assertEqual(shooter, goalie)
        self.assertEqual(shooter["shooterId"], 8482874)
        self.assertEqual(shooter["goalieTarget"], "five_hole")
        self.assertNotIn("edgeArea", shooter)
        self.assertFalse(out["skaters"]["8483570"]["joined_goal_events"])
        self.assertEqual(out["skaters"]["8483570"]["scouting"]["goals"], [wrong_scorer, unknown_scorer])

    def test_exact_snapshot_survives_joined_legacy_recap_source(self):
        from nhl_true_blender_engine.player_ledger_snapshot_review import key
        recap = "https://www.nhl.com/news/utah-columbus-recap"
        goal = dict(gameId="2026020027", eventId=458, shooterId=8477951, goalieId=8482982,
                    shooterName="Nick Schmaltz", date="2026-10-03", period=1,
                    timeInPeriod="16:31", emptyNet=False, officialShotType="snap",
                    source="https://api-web.nhle.com/v1/gamecenter/2026020027/play-by-play")
        legacy = dict(goal, source=recap, finishingAction="one_timer")
        receipt = dict(goal, fields={"edgeArea": {"source": recap, "value": "l_circle",
                                                 "type": "official_recap"}})
        official = {"skaters": {"8477951": [goal]}, "goalies": {"8482982": [goal]},
                    "snapshot_review": {key(goal): receipt}}
        out = build({}, {}, {"goalies": {"8482982": {"concessions": [legacy]}}},
                    {"annotations": [legacy]}, official)
        for role, pid in (("skaters", "8477951"), ("goalies", "8482982")):
            for view in ("official_goal_events", "joined_goal_events"):
                event = out[role][pid][view][0]
                self.assertEqual((event["edgeArea"], event["edgeAreaSource"]), ("l_circle", recap))
            joined = out[role][pid]["joined_goal_events"][0]
            self.assertEqual(joined["source"], recap)
            self.assertEqual(joined["finishingAction"], "one_timer")

    def test_matching_exact_mirrors_can_share_receipt_not_disputed_values(self):
        event = dict(gameId="2026020108", eventId=930, shooterId=8478502, goalieId=8475683,
                     date="2026-10-15", period=3, timeInPeriod="10:05", emptyNet=False,
                     officialShotType="snap")
        receipt = "https://www.nhl.com/video/gilbert-6406939592112"
        s = dict(event, finishingAction="snap", ledgerFinishSource=receipt,
                 goalieTarget="glove_side", ledgerTargetSource=receipt)
        g = dict(event, finishingAction="snap", goalieTarget="blocker_side")
        groups = {"skaters": {"a": {"joined_goal_events": [s]}},
                  "goalies": {"b": {"joined_goal_events": [g]}}}
        attach_matching_mirror_receipt(groups, {("2026020108", "930"): event})
        self.assertEqual(g["ledgerFinishSource"], receipt)
        self.assertEqual("blocker_side", g["goalieTarget"])
        self.assertNotIn("ledgerTargetSource", g)
        g.pop("ledgerFinishSource"); g["goalieId"] = 8476914
        attach_matching_mirror_receipt(groups, {("2026020108", "930"): event})
        self.assertNotIn("ledgerFinishSource", g)

    def test_display_repair_restores_only_the_audited_unicode_loss(self):
        pid = "8482447"
        source = f"https://api-web.nhle.com/v1/player/{pid}/landing"
        receipt = dict(playerId=pid, positionCode="G", raw_sha256="a"*64, shootsCatches="L",
                       source=source, verifiedDisplayName="Leevi Meriläinen",
                       replacesAsciiDamagedDisplayName="Leevi Merilinen")
        official = {"archived_profile_identities": {"records": [receipt]}}
        def make(label):
            return build({"goalies": {pid: {"name": label, "team": "OTT"}}},
                         {}, {}, {}, official)["goalies"][pid]
        fixed = make("Leevi Merilinen")
        self.assertEqual((fixed["name"], fixed["name_source"]), ("Leevi Meriläinen", source))
        self.assertEqual(fixed["permanent"]["name"], "Leevi Merilinen")
        self.assertEqual(fixed["team"], "OTT")
        self.assertEqual(make("L. Merilainen")["name"], "L. Merilainen")

    def test_named_official_archive_preserves_inactive_cards_by_role(self):
        def receipt(pid, pos, label):
            return dict(playerId=pid, positionCode=pos, raw_sha256="a"*64, shootsCatches="L",
                        source=f"https://api-web.nhle.com/v1/player/{pid}/landing", verifiedDisplayName=label)
        records = [receipt("8477831","G","Pheonix Copley"), receipt("8483699","D","Angus Booth"),
                   receipt("875","D",None), receipt("876","D","   ")]
        out = build({}, {}, {}, {}, {"archived_profile_identities": {"records": records}})
        self.assertEqual(list(out["skaters"]), ["8483699"])
        self.assertEqual(list(out["goalies"]), ["8477831"])
        for kind, pid, label in (("goalies","8477831","Pheonix Copley"), ("skaters","8483699","Angus Booth")):
            card = out[kind][pid]
            self.assertEqual(card["name"], label)
            self.assertFalse(card["active_season_profile"])
            self.assertIsNone(card["team"])
            self.assertFalse(card["joined_goal_events"])
            self.assertEqual(card["official_handedness"]["hand"], "L")


if __name__ == "__main__":
    unittest.main()
