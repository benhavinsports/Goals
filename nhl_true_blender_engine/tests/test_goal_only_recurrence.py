import unittest

from nhl_true_blender_engine.route_continuation import observed_dated_recurrence
from nhl_true_blender_engine.semantic_certification import audit_gate
from nhl_true_blender_engine.overlay_checks import credited_goal_zone_match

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

    def test_one_dated_credited_goal_passes_recurrence_without_shots(self):
        result = observed_dated_recurrence(
            {"distinctGoalDates": 1},
            {"datedAppearanceAlignmentVerified": False,
             "positiveDatedShotAppearances": 0},
        )
        self.assertTrue(result["datedGoalRecurrence"])
        self.assertTrue(result["datedScoringOrShotRecurrence"])

    def test_step3_credited_goal_zone_match_is_independent_of_action_and_recent_recurrence(self):
        scorer = [{
            "type":"goal","historicalGoalCreditedActorIdentity":True,
            "originZones":["Low Slot"],"shotType":"backhand",
            "date":"2026-09-25","eventId":"goal-1",
        }]
        goalie = [{
            "actualCreditedGoalConceded":True,"shotOrigin":"Low Slot",
            "shotType":"wrist","goalieId":"goalie-1","eventId":"goal-2",
        }]
        result = credited_goal_zone_match(scorer, goalie, "LOW_SLOT")
        self.assertTrue(result["creditedGoalZoneMatch"])
        self.assertTrue(result["goalieWeakOriginMatch"])
        evidence = {**result, "opponentDefenderAvoidZone":None}
        gaps = audit_gate("Step3", evidence, SOURCE, "PROJECTED")
        self.assertFalse(any(x.startswith("STEP3_") for x in gaps))

    def test_step3_shot_attempt_overlap_cannot_substitute_for_credited_goal_zone(self):
        scorer = [{
            "type":"shot-on-goal","historicalGoalCreditedActorIdentity":False,
            "originZones":["Low Slot"],"shotType":"wrist",
        }]
        goalie = [{
            "actualCreditedGoalConceded":True,"shotOrigin":"Low Slot",
            "shotType":"wrist","goalieId":"goalie-1",
        }]
        result = credited_goal_zone_match(scorer, goalie, "Low Slot")
        self.assertFalse(result["creditedGoalZoneMatch"])
        evidence = {**result, "opponentDefenderAvoidZone":None}
        gaps = audit_gate("Step3", evidence, SOURCE, "PROJECTED")
        self.assertIn("STEP3_ATTACK_ZONE_NOT_PROVED", gaps)

    def test_step10_requires_explicit_own_route_area_field(self):
        gaps = audit_gate("Step10", {
            "targetGoalieId":"goalie-1",
            "ownCreditedGoalOrigin":"Low Slot",
        }, SOURCE, "PROJECTED")
        self.assertIn("STEP10_GOALIE_ROUTE_NOT_PROVED", gaps)
        gaps = audit_gate("Step10", {
            "targetGoalieId":"goalie-1",
            "ownCreditedGoalOrigin":"Low Slot",
            "ownRouteArea":"Low Slot",
        }, SOURCE, "PROJECTED")
        self.assertFalse(any(x.startswith("STEP10_") for x in gaps))

    def test_g7_shot_only_is_not_certified(self):
        gaps = audit_gate(
            "G7",
            {"eventLogReconciled": True,
             "datedScoringOrShotRecurrence": True,
             "datedGoalRecurrence": False,
             "datedOwnShotRecurrence": True},
            SOURCE, "PROJECTED",
        )
        self.assertIn("G7_NO_DATED_CREDITED_GOAL_EVIDENCE", gaps)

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

    def test_g5_shot_overlap_cannot_pass_without_credited_goal_match(self):
        gaps = audit_gate(
            "G5",
            {"goalieAlignedOwnRoutes": ["LOW_SLOT"],
             "weakZones": {"LOW_SLOT": {"shotsAgainst": 80}},
             "shooterZone": "LOW_SLOT",
             "selectedRouteCreditedGoals": 2},
            SOURCE, "PROJECTED",
        )
        self.assertIn("G5_NO_MATCHED_CREDITED_SCORER_AND_GOALIE_GOAL_EVENTS", gaps)

    def test_g5_credited_goal_to_credited_goal_match_passes(self):
        gaps = audit_gate(
            "G5",
            {"historicalGoalTypeToGoalieConcessionMatchFound": True,
             "shooterGoalEventsReviewed": 2,
             "goalieConcededGoalEventsReviewed": 4,
             "creditedGoalToCreditedGoalMatches": [{"scorerGoalEventId": 12}],
             "shotMetricsCannotPassOrEliminateG5": True},
            SOURCE, "PROJECTED",
        )
        self.assertFalse(any(x.startswith("G5_") for x in gaps))

    def test_g9_shot_zone_overlap_cannot_pass_without_goal_concession(self):
        gaps = audit_gate(
            "G9",
            {"independentDefensiveCoverageReviewed": True,
             "defensiveGoalConcessionsActuallyReviewed": True,
             "shooterZone": "LOW_SLOT",
             "redAvoid": [],
             "shotVolumeNotGoalScoringVeto": True},
            SOURCE, "PROJECTED",
        )
        self.assertIn("G9_NO_MATCHED_CREDITED_SCORER_AND_DEFENSE_GOAL_ZONES", gaps)

    def test_g9_requires_scorer_and_defense_credited_goal_zone_match(self):
        gaps = audit_gate(
            "G9",
            {"independentDefensiveCoverageReviewed": True,
             "defensiveGoalConcessionsActuallyReviewed": True,
             "goalZoneConcessionSupported": True,
             "scorerCreditedGoalZones": ["LOW_SLOT"],
             "matchedCreditedGoalConcessions": [{"zone": "Low Slot"}],
             "shotVolumeNotGoalScoringVeto": True},
            SOURCE, "PROJECTED",
        )
        self.assertFalse(any(x.startswith("G9_") for x in gaps))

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
