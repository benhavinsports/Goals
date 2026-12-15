import csv
import io
import unittest
import zipfile
from copy import deepcopy

from nhl_true_blender_engine.ledger_moneypuck_events import attach, REQUIRED


def source(**overrides):
    row = dict.fromkeys(REQUIRED, "")
    row.update(season="2026", game_id="2000" + "1", shotID="mp-9", event="GOAL", goal="1",
               period="2", time="1320", shooterPlayerId="41", goalieIdForShot="31",
               shotOnEmptyNet="0", shotType="WRIST", arenaAdjustedXCord="85",
               arenaAdjustedYCord="3", shotRebound="1", shotRush="0", lastEventCategory="SHOT",
               lastEventTeam="HOME", team="HOME", timeSinceLastEvent="2")
    return row | overrides


def archive(*rows):
    f = io.StringIO()
    export = csv.DictWriter(f, fieldnames=sorted(REQUIRED))
    export.writeheader()
    export.writerows(rows)
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        z.writestr("shots_2026.csv", f.getvalue())
    return b.getvalue()


def view(**overrides):
    r = dict(gameId="2026020001", eventId=73, period=2, timeInPeriod="02:00",
             shooterId=41, goalieId=31, emptyNet=False, officialShotType="wrist")
    r.update(overrides)
    skater = {k: [deepcopy(r)] for k in ("official_goal_events", "joined_goal_events")}
    goalie = deepcopy(skater)
    return {"skaters": {"41": skater}, "goalies": {"31": goalie} if not r["emptyNet"] else {}}


class MoneyPuckGoalEvidence(unittest.TestCase):
    def test_exact_join_and_all_four_mirrors_without_changing_net_entry(self):
        s = attach(view(goalieTarget="glove_side", finishingAction="one_timer"), archive(source()), 2026)
        for role in ("skaters", "goalies"):
            for key in ("official_goal_events", "joined_goal_events"):
                e = next(iter(s[role].values()))[key][0]
                self.assertEqual(e["eventId"], 73)
                self.assertEqual(e["goalieTarget"], "glove_side")
                self.assertEqual(e["finishingAction"], "one_timer")
                self.assertEqual(e["shooterArchetype"], "rebound_finisher")
                self.assertEqual(e["moneyPuckGoalEvidence"]["providerShotId"], "mp-9")
                self.assertEqual(e["moneyPuckGoalEvidence"]["releaseXYFeet"], [85, 3])
        self.assertEqual(s["moneypuck_goal_event_coverage"]["exact_linked_goals"], 1)

    def test_wrong_time_goalie_shooter_empty_or_duplicate_stays_open(self):
        for patch in ({"time":"1319"}, {"goalieIdForShot":"32"}, {"shooterPlayerId":"8"},
                      {"shotOnEmptyNet":"1"}, {"event":"MISS"}, {"season":"2025"}, {"game_id":"21999"}):
            s = attach(view(), archive(source(**patch)), 2026)
            self.assertNotIn("moneyPuckGoalEvidence", s["skaters"]["41"]["official_goal_events"][0])
        s = attach(view(), archive(source(), source(shotID="mp-10")), 2026)
        self.assertNotIn("moneyPuckGoalEvidence", s["skaters"]["41"]["official_goal_events"][0])

    def test_no_overwrite_or_archetype_from_rush_or_a_missed_prior_shot(self):
        s = attach(view(shooterArchetype="interior_receiver"), archive(source()), 2026)
        self.assertEqual("interior_receiver", s["skaters"]["41"]["joined_goal_events"][0]["shooterArchetype"])
        for row in (source(shotRebound="0", shotRush="1"), source(lastEventCategory="MISS"),
                    source(lastEventTeam="AWAY"), source(timeSinceLastEvent="8")):
            e = attach(view(), archive(row), 2026)["skaters"]["41"]["joined_goal_events"][0]
            self.assertIn("moneyPuckGoalEvidence", e)
            self.assertNotIn("shooterArchetype", e)

    def test_net_front_requires_agreeing_credited_tip_and_tight_geometry(self):
        for official, x, expect in (("tip-in", "85", True), ("tip-in", "65", False), ("wrist", "85", False)):
            s = attach(view(officialShotType=official), archive(source(shotType="TIP", shotRebound="0", arenaAdjustedXCord=x)), 2026)
            row = s["skaters"]["41"]["joined_goal_events"][0]
            self.assertEqual(row.get("shooterArchetype"), "net_front_redirector" if expect else None)
            self.assertNotIn("goalieTarget", row)
            self.assertNotIn("edgeArea", row)

    def test_empty_net_has_only_shooter_rows_and_no_goalie_or_archetype_invention(self):
        s = attach(view(emptyNet=True, goalieId=None), archive(source(shotOnEmptyNet="1", goalieIdForShot="0")), 2026)
        e = s["skaters"]["41"]["joined_goal_events"][0]
        self.assertIn("moneyPuckGoalEvidence", e)
        self.assertNotIn("shooterArchetype", e)
        self.assertEqual({}, s["goalies"])


class MoneyPuckScoutingPublication(unittest.TestCase):
    def test_publisher_uses_existing_input_and_does_not_backdate_or_select(self):
        from datetime import datetime, timezone
        from nhl_true_blender_engine.ledger_moneypuck_events import publish_scouting_archetypes
        from unrestricted.ledger_handoff import profile_labels
        nhl = "https://api-web.nhle.com/v1/gamecenter/2026020001/play-by-play"
        s = attach(view(source=nhl, date="2026-12-12"), archive(source()), 2026)
        s["generated_at"] = "2026-12-15T14:00:00Z"
        saved = {"schema_version": 1, "date": "2026-12-15", "as_of": "2026-12-15T13:00:00Z",
                 "skaters": {"41": {"goals": [], "name": "Player", "hands": [{"hand":"L"}]}},
                 "goalies": {"31": {"concessions": [], "edge": {"source":"unchanged"}}}}
        self.assertEqual(publish_scouting_archetypes(s, saved), 1)
        self.assertEqual(saved["skaters"]["41"]["hands"], [{"hand":"L"}])
        self.assertEqual(saved["goalies"]["31"]["edge"], {"source":"unchanged"})
        e = saved["skaters"]["41"]["goals"][0]
        self.assertEqual(e, saved["goalies"]["31"]["concessions"][0])
        self.assertNotIn("edgeArea", e)
        self.assertNotIn("goalieTarget", e)
        self.assertEqual(profile_labels({}, saved["skaters"]["41"], datetime(2026,12,15,13,59,tzinfo=timezone.utc)), [])
        self.assertEqual(profile_labels({}, saved["skaters"]["41"], datetime(2026,12,15,14,1,tzinfo=timezone.utc)), ["rebound_finisher"])
        self.assertEqual(publish_scouting_archetypes(s, saved), 0)
        self.assertEqual(len(saved["skaters"]["41"]["goals"]), 1)

    def test_conflicting_scouting_receipt_is_preserved_instead_of_mirroring_new_tag(self):
        from nhl_true_blender_engine.ledger_moneypuck_events import publish_scouting_archetypes
        raw = dict(source="https://api-web.nhle.com/v1/gamecenter/2026020001/play-by-play", date="2026-12-12")
        s = attach(view(**raw), archive(source()), 2026)
        s["generated_at"] = "2026-12-15T14:00:00Z"
        existing = s["skaters"]["41"]["official_goal_events"][0].copy()
        existing["shooterArchetype"] = "interior_receiver"
        saved = {"schema_version":1,"date":"2026-12-15","as_of":"2026-12-15T13:00:00Z",
                 "skaters":{"41":{"goals":[existing]}},"goalies":{"31":{"concessions":[]}}}
        self.assertEqual(publish_scouting_archetypes(s, saved), 0)
        self.assertEqual(saved["skaters"]["41"]["goals"][0]["shooterArchetype"], "interior_receiver")
        self.assertFalse(saved["goalies"]["31"]["concessions"])

    def test_named_official_scorer_correction_does_not_copy_origin_or_touch_other_rows(self):
        from nhl_true_blender_engine.ledger_moneypuck_events import publish_scouting_archetypes
        game = "2026020509"
        nhl = f"https://api-web.nhle.com/v1/gamecenter/{game}/play-by-play"
        recap = "https://www.nhl.com/news/washington-capitals-seattle-kraken-game-recap-december-10-2026"
        v = view(gameId=game, eventId=76, date="2026-12-10", source=nhl,
                 shooterId=8482874, goalieId=8480313, assistIds=[8483570], period=1,
                 timeInPeriod="02:17", officialShotType="tip-in", goalieTarget="five_hole",
                 ledgerTargetSource=recap, finishingAction="deflection", ledgerFinishSource=recap)
        s = attach(v, archive(source(game_id="20509", period="1", time="137",
                                     shooterPlayerId="8482874", goalieIdForShot="8480313",
                                     shotType="TIP", shotRebound="0")), 2026)
        s["generated_at"] = "2026-12-15T14:00:00Z"
        old = dict(gameId=game, eventId=76, date="2026-12-10", shooterId=8483570,
                   goalieId=8480313, edgeArea="r_point", source=recap)
        other = dict(old, eventId=77)
        saved = {"schema_version":1, "date":"2026-12-15", "as_of":"2026-12-15T13:00:00Z",
                 "skaters":{"8483570":{"goals":[old.copy(), other]}},
                 "goalies":{"8480313":{"concessions":[old.copy()]}}}
        self.assertEqual(publish_scouting_archetypes(s, saved), 1)
        self.assertEqual(saved["skaters"]["8483570"]["goals"], [other])
        [e] = saved["skaters"]["8482874"]["goals"]
        self.assertEqual(saved["goalies"]["8480313"]["concessions"], [e])
        self.assertEqual((e["finishingAction"], e["goalieTarget"]), ("deflection", "five_hole"))
        self.assertNotIn("edgeArea", e)
        self.assertEqual(e["published_at"], s["generated_at"])
        self.assertEqual(publish_scouting_archetypes(s, saved), 0)


    def test_publish_existing_official_archetype_only_when_both_cards_agree(self):
        from nhl_true_blender_engine.ledger_moneypuck_events import publish_scouting_archetypes
        clip = "https://www.nhl.com/video/official-credited-goal-123"
        game = "2026020001"
        raw = dict(source=f"https://api-web.nhle.com/v1/gamecenter/{game}/play-by-play",
                   date="2026-12-12", shooterArchetypeSource=clip,
                   shooterArchetype="interior_receiver")
        fixed = view(**raw)
        fixed["generated_at"] = "2026-12-15T14:00:00Z"
        saved = dict(schema_version=1, as_of="2026-12-15T13:00:00Z",skaters={},goalies={})
        for field, value in [("shooterArchetypeSource", "https://www.espn.com/example"),
                             ("shooterArchetype", "uncertain"), ("goalieId", 32)]:
            bad = deepcopy(fixed)
            bad["goalies"]["31"]["official_goal_events"][0][field] = value
            self.assertEqual(publish_scouting_archetypes(bad, saved), 0)
            self.assertFalse(saved["skaters"])
        self.assertEqual(publish_scouting_archetypes(fixed, saved), 1)
        [goal] = saved["skaters"]["41"]["goals"]
        self.assertEqual([goal], saved["goalies"]["31"]["concessions"])
        self.assertEqual(goal["shooterArchetypeSource"], clip)
        self.assertEqual(goal["published_at"], fixed["generated_at"])
        self.assertEqual(publish_scouting_archetypes(fixed, saved), 0)

    def test_publish_only_an_exact_existing_official_route_and_keep_conflicts(self):
        from nhl_true_blender_engine.ledger_moneypuck_events import publish_scouting_archetypes
        from unrestricted.ledger_handoff import connect_goal_events, ledgers_by_id
        from datetime import datetime, timezone
        clip = "https://www.nhl.com/video/official-credited-goal-123"
        nhl = "https://api-web.nhle.com/v1/gamecenter/2026020001/play-by-play"
        spec = dict(finishingAction="one_timer", goalieTarget="glove_side", edgeArea="r_circle",
                    ledgerFinishSource="https://www.nhl.com/blackhawks/news/credited-goal",
                    ledgerTargetSource=clip, edgeAreaSource=clip)
        fixed = view(**spec, source=nhl, date="2026-12-12")
        fixed["generated_at"] = "2026-12-15T14:00:00Z"
        cutoff = datetime(2026,12,15,14,1,tzinfo=timezone.utc)
        saved = dict(schema_version=1, as_of="2026-12-15T13:00:00Z",skaters={},goalies={})
        wrong = deepcopy(fixed)
        wrong["goalies"]["31"]["official_goal_events"][0]["goalieTarget"] = "five_hole"
        self.assertEqual(publish_scouting_archetypes(wrong, deepcopy(saved)), 0)
        conflicted = deepcopy(saved)
        bad = dict(fixed["goalies"]["31"]["official_goal_events"][0], edgeArea="l_circle")
        conflicted["goalies"] = {"31": {"concessions": [bad]}}
        self.assertEqual(publish_scouting_archetypes(fixed, conflicted), 0)
        self.assertEqual(conflicted["goalies"]["31"]["concessions"][0]["edgeArea"], "l_circle")
        self.assertEqual(publish_scouting_archetypes(fixed, saved), 1)
        [result] = connect_goal_events([dict(gameId="2026020001", eventId=73, shooterId=41, goalieId=31)],
                                       ledgers_by_id({}, saved, cutoff))
        self.assertEqual([result[x] for x in ("finishingAction", "goalieTarget", "edgeArea")],
                         ["one_timer", "glove_side", "r_circle"])
        self.assertEqual(publish_scouting_archetypes(fixed, saved), 0)


    def test_open_field_conflict_is_not_republished_but_clean_evidence_is_kept(self):
        from nhl_true_blender_engine.ledger_moneypuck_events import publish_scouting_archetypes
        sport = "https://www.nhl.com/video/official-credited-goal-123"
        nhl = "https://api-web.nhle.com/v1/gamecenter/2026020001/play-by-play"
        spec = dict(finishingAction="one_timer", goalieTarget="glove_side", edgeArea="r_circle",
                    ledgerFinishSource=sport, ledgerTargetSource=sport, edgeAreaSource=sport,
                    shooterArchetype="interior_receiver", shooterArchetypeSource=sport)
        flag = dict(game_id="2026020001", event_id_number="73", scorer_id="41",
                    goalie_id="31", field="goalieTarget", resolved=False)
        snap = view(**spec, source=nhl, date="2026-12-12", field_conflicts=[flag])
        snap["generated_at"] = "2026-12-15T14:00:00Z"
        before = dict(snap["skaters"]["41"]["official_goal_events"][0])
        unrelated = dict(before, eventId=74)
        saved = dict(schema_version=1, as_of="2026-12-15T13:00:00Z",
                     skaters={"41":{"goals":[before.copy(), unrelated]}},
                     goalies={"31":{"concessions":[before.copy()]}})
        self.assertEqual(publish_scouting_archetypes(snap, saved), 1)
        for row in (saved["skaters"]["41"]["goals"][0], saved["goalies"]["31"]["concessions"][0]):
            self.assertNotIn("goalieTarget", row)
            self.assertNotIn("ledgerTargetSource", row)
            self.assertEqual(row["finishingAction"], "one_timer")
            self.assertEqual(row["edgeArea"], "r_circle")
            self.assertEqual(row["shooterArchetype"], "interior_receiver")
        self.assertEqual(unrelated["goalieTarget"], "glove_side")
        self.assertEqual(snap["skaters"]["41"]["official_goal_events"][0]["goalieTarget"], "glove_side")
        self.assertEqual(publish_scouting_archetypes(snap, saved), 0)
