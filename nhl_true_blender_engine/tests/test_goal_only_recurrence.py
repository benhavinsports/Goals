import unittest

from nhl_true_blender_engine.route_continuation import observed_dated_recurrence
from nhl_true_blender_engine.semantic_certification import audit_gate

SOURCE = ["https://example.test/official-nhl-goal-events"]


class GoalOnlyRecurrenceTests(unittest.TestCase):
    def test_shot_recurrence_cannot_pass_g7(self):
        result = observed_dated_recurrence(
            {"distinctGoalDates": 0},
            {"datedAppearanceAlignmentVerified": True,
             "positiveDatedShotAppearances": 5},
        )
        self.assertFalse(result["datedGoalRecurrence"])
        self.assertFalse(result["datedScoringOrShotRecurrence"])
        self.assertTrue(result["datedOwnShotRecurrence"])
        self.assertTrue(result["shotsAreContextOnlyNotSelectionEvidence"])

    def test_two_distinct_credited_goal_dates_pass_recurrence_without_shots(self):
        result = observed_dated_recurrence(
            {"distinctGoalDates": 2},
            {"datedAppearanceAlignmentVerified": False,
             "positiveDatedShotAppearances": 0},
        )
        self.assertTrue(result["datedGoalRecurrence"])
        self.assertTrue(result["datedScoringOrShotRecurrence"])

    def test_g7_shot_only_is_not_certified(self):
        gaps = audit_gate(
            "G7",
            {"eventLogReconciled": True,
             "datedScoringOrShotRecurrence": True,
             "datedGoalRecurrence": False,
             "datedOwnShotRecurrence": True},
            SOURCE, "PROJECTED",
        )
        self.assertIn("G7_NO_REPEAT_DATED_CREDITED_GOAL_EVIDENCE", gaps)

    def test_g11_shot_only_is_not_certified(self):
        gaps = audit_gate(
            "G11",
            {"recentOwnAttempts": [2, 3, 4],
             "shotContinuation": {"valid": True,
                                  "repeatedOwnShotPressure": True,
                                  "positiveShotAppearances": 3},
             "currentShotPressureInSelectedRoute": True,
             "selectedRouteRecentOrigin": {"shotsOnGoal": 9}},
            SOURCE, "PROJECTED",
        )
        self.assertIn(
            "G11_NO_DATED_CREDITED_GOAL_CONTINUATION_IN_SELECTED_ROUTE", gaps
        )

    def test_g11_requires_recent_credited_goal_in_selected_route(self):
        gaps = audit_gate(
            "G11",
            {"goalContinuationInSelectedRoute": True,
             "selectedRouteRecentGoalEvents": ["2026120301:goal-4"],
             "selectedRouteRecentOrigin": {"ownedGoals": 1}},
            SOURCE, "PROJECTED",
        )
        self.assertFalse(any(x.startswith("G11_") for x in gaps))

    def test_overlay_step9_shot_only_is_not_certified(self):
        gaps = audit_gate(
            "Step9",
            {"independentOverlayEvaluation": True,
             "checkedBeforeG18": True,
             "masterGateVerdictCopied": False,
             "recentRouteContinuationMeasured": True,
             "ownShotContinuationEvidence": {"repeatedOwnShotPressure": True,
                                             "positiveShotAppearances": 3},
             "currentShotPressureInSelectedRoute": True,
             "selectedRouteRecentOrigin": {"shotsOnGoal": 8}},
            SOURCE, "PROJECTED",
        )
        self.assertIn("STEP9_DATED_CREDITED_GOAL_CONTINUATION_NOT_PROVED", gaps)

    def test_overlay_step9_goal_route_passes_without_shot_evidence(self):
        gaps = audit_gate(
            "Step9",
            {"independentOverlayEvaluation": True,
             "checkedBeforeG18": True,
             "masterGateVerdictCopied": False,
             "goalContinuationInSelectedRoute": True,
             "datedGoalEventsInSelectedRoute": ["2026120301:goal-4"],
             "selectedRouteRecentOrigin": {"ownedGoals": 1}},
            SOURCE, "PROJECTED",
        )
        self.assertFalse(any(x.startswith("STEP9_") for x in gaps))


if __name__ == "__main__":
    unittest.main()
