"""Opening-day master binding compliance is evidence, not selection.

This deliberately NEVER modifies the original G0–G18 rules or imposes a new
Core issuance blocker. Source: saved Sept29–Nov3 master + Nov19 phase2 receipt.
"""
import unittest
from nhl_true_blender_engine.engine import MASTER, GATE_PATCHES, gate_record
from nhl_true_blender_engine.semantic_certification import audit_gate
from nhl_true_blender_engine.original_master_patch_requirements import (
    ORIGINAL_MASTER_REQUIRED_BINDINGS, original_master_patch_binding_audit)


class OriginalMasterGateSourceTests(unittest.TestCase):
    def test_exact_original_gate_inventory_and_required_patch_count(self):
        self.assertEqual(list(ORIGINAL_MASTER_REQUIRED_BINDINGS), MASTER)
        self.assertEqual(len(MASTER), 20)
        self.assertEqual(sum(map(len,ORIGINAL_MASTER_REQUIRED_BINDINGS.values())),67)

    def test_missing_registrations_explicit_not_falsely_marked_executed(self):
        report=original_master_patch_binding_audit(GATE_PATCHES)
        self.assertEqual(report["masterRequiredBindings"],67)
        self.assertEqual(report["missingRegistrationCount"],40)
        self.assertIn("PATCH_RECIPIENT_LOCK_V1",
                      report["byGate"]["G10.5"]["missingRequiredBindingIds"])
        self.assertIn("PATCH_OFFICIAL_SCORERS_V1",
                      report["byGate"]["G18"]["missingRequiredBindingIds"])
        self.assertTrue(report["notGateDecisionOrImplementationCertification"])
        self.assertTrue(report["notASelectionBlocker"])

    def test_step0_accepts_the_actual_overlay_goal_receipt_shape(self):
        evidence={
            "independentOverlayEvaluation":True,
            "checkedBeforeG18":True,
            "masterGateVerdictCopied":False,
            "goalieGoalOnlyHistoryReviewed":True,
            "targetGoalie":"8476434",
            "goalieCreditedGoalEvents":[{
                "actualCreditedGoalConceded":True,
                "goalieId":"8476434",
                "sourceUrl":"https://api-web.nhle.com/v1/gamecenter/2026020001/play-by-play",
            }],
            "goalieCreditedGoalZones":["High Slot"],
            "shotMetricsNotUsedForStep0":True,
        }
        source=["https://api-web.nhle.com/v1/gamecenter/2026020001/play-by-play"]
        self.assertEqual(audit_gate("Step0",evidence,source,"PROJECTED"),[])
        evidence["goalieCreditedGoalZones"]=[]
        self.assertIn("STEP0_GOALIE_NOT_REVIEWED",
                      audit_gate("Step0",evidence,source,"PROJECTED"))

    def test_original_disposition_evidence_and_order_never_changed(self):
        for gate in MASTER:
            for status in ("PASS","ELIMINATED","NOT_EXECUTED"):
                record=gate_record({"id":"2026020001"},"8471101",gate,status,
                                   {"actualGoalActor":"8471101"},["https://api-web.nhle.com/v1/test"])
                detail=record["details"]
                self.assertEqual(record["disposition"],status)
                self.assertEqual(detail["evidence"]["actualGoalActor"],"8471101")
                self.assertEqual(detail["executionIndex"],MASTER.index(gate))
                self.assertEqual(detail["sourceIds"],["https://api-web.nhle.com/v1/test"])
                self.assertEqual(detail["originalMasterRequiredPatchCount"],
                                 len(ORIGINAL_MASTER_REQUIRED_BINDINGS[gate]))
                self.assertEqual(detail["unregisteredOriginalMasterPatches"],
                                 sorted(set(ORIGINAL_MASTER_REQUIRED_BINDINGS[gate])
                                        -set(GATE_PATCHES[gate])))
                self.assertTrue(detail["patchIdRegistrationIsNotGateExecutionProof"])
                self.assertTrue(detail["originalMasterRequirementsDoNotChangeVerdict"])


if __name__=="__main__":
    unittest.main()
