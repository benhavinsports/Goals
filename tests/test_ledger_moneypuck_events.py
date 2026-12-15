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
