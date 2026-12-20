import copy
import unittest

from nhl_true_blender_engine.ledger_identity_evidence import build, canonical


def fixture():
    event = {
        "gameId": "2026020001", "eventId": 10, "date": "2026-10-01",
        "shooterId": "8470001", "goalieId": "8470002", "emptyNet": False,
        "period": 1, "timeInPeriod": "02:03", "observed_at": "2026-10-02T00:00:00Z",
        "source": "https://api-web.nhle.com/v1/gamecenter/2026020001/play-by-play",
    }
    return {
        "as_of": "2026-10-02T01:00:00Z",
        "official_season_coverage": {"season": "20262027", "credited_goals": 1},
        "skaters": {"8470001": {"player_id": "8470001", "official_goal_events": [event]}},
        "goalies": {"8470002": {"player_id": 8470002, "official_goal_events": [dict(event)]}},
    }


class TestLedgerIdentityEvidence(unittest.TestCase):
    def test_repeat_and_card_copies_are_idempotent(self):
        src = fixture()
        first = build(src)
        self.assertEqual(first["current_credited_goal_count"], 1)
        self.assertEqual(len(first["receipts"]), 1)
        self.assertEqual(canonical(first), canonical(build(src, first)))
        self.assertEqual(first["receipts"][0]["normalized_value"]["goalie"], "nhl:player:8470002")

    def test_credited_scorer_correction_retains_both_receipts(self):
        old = build(fixture())
        src = fixture()
        row = src["skaters"].pop("8470001")["official_goal_events"][0]
        row.update(shooterId="8470003", observed_at="2026-10-02T03:00:00Z")
        src["skaters"]["8470003"] = {"player_id": "8470003", "official_goal_events": [row]}
        src["goalies"]["8470002"]["official_goal_events"] = [dict(row)]
        combined = build(src, old)
        self.assertEqual(len(combined["events"]), 1)
        self.assertEqual(len(combined["receipts"]), 2)
        self.assertEqual(next(iter(combined["events"].values()))["conflicting_fields"], ["scorer"])

    def test_empty_net_does_not_create_a_goalie_identity(self):
        src = fixture()
        src["skaters"]["8470001"]["official_goal_events"][0].update(goalieId=None, emptyNet=True)
        src["goalies"]["8470002"]["official_goal_events"] = []
        self.assertIsNone(build(src)["receipts"][0]["normalized_value"]["goalie"])

    def test_bad_card_link_or_unreconciled_total_is_rejected(self):
        src = fixture()
        src["skaters"]["8470001"]["official_goal_events"][0]["shooterId"] = "8470003"
        with self.assertRaisesRegex(ValueError, "wrong skater"):
            build(src)
        src = fixture()
        src["official_season_coverage"]["credited_goals"] = 2
        with self.assertRaisesRegex(ValueError, "count disagrees"):
            build(src)

    def test_tampered_prior_receipt_is_rejected(self):
        old = copy.deepcopy(build(fixture()))
        old["receipts"][0]["raw_value"]["period"] = 2
        with self.assertRaisesRegex(ValueError, "modified receipt"):
            build(fixture(), old)

    def test_event_source_must_belong_to_game(self):
        src = fixture()
        src["skaters"]["8470001"]["official_goal_events"][0]["source"] += "?other"
        with self.assertRaisesRegex(ValueError, "source does not match"):
            build(src)
