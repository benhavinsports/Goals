import unittest
from unrestricted.nhl_recap_evidence import extract, recap_url

SOURCE = "https://www.nhl.com/news/fixture"
STAMP = "2026-12-03T15:00:00Z"
G = dict(gameId="447",eventId=1,date="2026-12-02",shooterId=11,goalieId=12,
         emptyNet=False,scorer_last_name="Keller",period=1,time_in_period="09:49")

def parse(body, g=G):
    return extract(f'<div class="oc-c-markdown-stories">{body}</div>',[g],SOURCE,STAMP)

class Recaps(unittest.TestCase):
    def test_exact_event_body_target_and_finish(self):
        row, = parse("<p>Keller scored at 9:49 of the first, finishing with a wrist shot over the blocker.</p>")
        self.assertEqual((row["gameId"],row["eventId"],row["goalieTarget"],row["finishingAction"]),
                         ("447",1,"blocker_side","wrist"))
        self.assertEqual((row["source"],row["published_at"]),(SOURCE,STAMP))

    def test_missing_or_non_goalie_target_remains_unknown(self):
        for paragraph in [
            "Keller scored at 9:49 of the first with a wrist shot from the slot.",
            "Keller scored at 9:49 of the first with a wrist shot to the far side.",
            "Keller scored at 9:49 of the first with a wrist shot over the blocker, then the goal was waved off.",
            "Lee scored at 9:49 of the first with a wrist shot over the blocker.",
            "Keller scored at 9:49 of the third with a wrist shot over the blocker.",
        ]:
            self.assertEqual(parse(f'<p>{paragraph}</p>'),[])
        self.assertEqual(parse("<p>Keller scored with a wrist shot over the blocker at 9:49 of the first.</p>",
                               dict(G,emptyNet=True)),[])

    def test_keeps_defense_and_origin_even_without_net_entry(self):
        row, = parse("<p>Keller scored at 9:49 of the first on the rush through a screen.</p>",
                     dict(G, officialShotType="wrist"))
        self.assertEqual((row["eventId"], row["defensiveBreakdown"], row["opportunityOrigin"]),
                         (1, "screen", "rush"))
        self.assertEqual(row["source"], SOURCE)
        self.assertNotIn("goalieTarget", row)
        self.assertNotIn("finishingAction", row)

    def test_conflicting_goalie_zones_do_not_erase_independent_context(self):
        row, = parse("<p>Keller scored at 9:49 of the first through a screen. "
                     "The recap mentioned both blocker-side and glove-side.</p>")
        self.assertEqual(row["defensiveBreakdown"], "screen")
        self.assertNotIn("goalieTarget", row)

    def test_described_one_timing_overrides_generic_credited_shot_type(self):
        row, = parse("<p>Keller scored at 9:49, one-timing a pass over the glove.</p>",
                     dict(G, officialShotType="snap"))
        self.assertEqual(row["finishingAction"], "one_timer")

    def test_explicit_defenders_beaten_off_rush_are_independent_of_goalie_zone(self):
        row, = parse("<p>Keller tied it at 9:49, beating two defenders to the net off the rush "
                     "and redirecting a centering pass past the extended pad.</p>")
        self.assertEqual((row["opportunityOrigin"], row["defensiveBreakdown"]),
                         ("rush", "beaten_to_net"))
        self.assertNotIn("goalieTarget", row)

    def test_intercepted_pass_into_goal_is_recorded_for_defense_without_a_goalie_zone(self):
        row, = parse("<p>Keller made it 2-1 at 9:49 of the first. "
                     "Bailey intercepted Carter's pass behind the net and found Keller, "
                     "who lifted the puck over the pad.</p>")
        self.assertEqual(row["opportunityOrigin"], "turnover")
        self.assertEqual(row["defensiveBreakdown"], "intercepted_pass")
        self.assertNotIn("goalieTarget", row)

    def test_exact_dated_recap(self):
        self.assertTrue(recap_url(dict(away_team="WPG",home_team="UTA",date=G["date"])).endswith(
            "winnipeg-jets-utah-mammoth-game-recap-december-2-2026"))
