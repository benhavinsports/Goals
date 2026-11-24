"""Original opening-season master gate-to-patch binding REQUIREMENTS.

Source: NHL_Blender_Automated_Run_State.json, recalibration_patch,
cross_chat_calibration, and the lossless 2026-11-19
phase2_execution_receipts.required_patch_bindings.

The September 29–November 3 historical review is the original method context.
This table is the 67 specified REQUIRED bindings, not proof that 67 code
corrections ran. It must NEVER change gate dispositions, choose a recipient,
block G18, mark a status CONFIRMED, or rewrite a frozen Core.
"""

ORIGINAL_MASTER_REQUIRED_BINDINGS = {
    "G0": (
        "PATCH_2026_11_05_EXECUTION_MATRIX_V1",
        "PATCH-NOV12-G0-GOALIE-BRANCH-INTEGRITY",
    ),
    "G1": ("UTA-G105-G17-2026-11-08",),
    "G2": ("PATCH_2026_11_05_EXECUTION_MATRIX_V1",),
    "G3": (
        "PATCH_2026_11_05_EXECUTION_MATRIX_V1",
        "PATCH-NOV12-G0-GOALIE-BRANCH-INTEGRITY",
    ),
    "G4": ("PATCH-NOV12-G7-MAP-COVERAGE-INTEGRITY",),
    "G5": (
        "PATCH_2026_11_05_EXECUTION_MATRIX_V1",
        "PATCH-NOV12-G0-GOALIE-BRANCH-INTEGRITY",
    ),
    "G6": (
        "PATCH_2026_11_05_EXECUTION_MATRIX_V1",
        "TBL-G105-G17-2026-11-08",
        "UTA-G105-G17-2026-11-08",
    ),
    "G7": (
        "PATCH_2026_11_05_EXECUTION_MATRIX_V1",
        "TBL-G105-G17-2026-11-08",
        "UTA-G105-G17-2026-11-08",
        "PATCH-NOV12-G7-MAP-COVERAGE-INTEGRITY",
    ),
    "G8": (
        "PATCH_2026_11_05_EXECUTION_MATRIX_V1",
        "UTA-G105-G17-2026-11-08",
    ),
    "G9": ("PATCH_2026_11_05_EXECUTION_MATRIX_V1",),
    "G10": (
        "PATCH_2026_11_05_EXECUTION_MATRIX_V1",
        "PATCH-NOV12-G10.5-EXPLICIT-SEPARATION",
    ),
    "G10.5": (
        "PATCH_2026_11_05_EXECUTION_MATRIX_V1",
        "PATCH_RECIPIENT_LOCK_V1",
        "PATCH_G10_5_G16_COMPARE_V2",
        "PATCH_HISTORICAL_MULTIVERSION_OCT08_10_V1",
        "TBL-G105-G17-2026-11-08",
        "UTA-G105-G17-2026-11-08",
        "PATCH-NOV12-G10.5-EXPLICIT-SEPARATION",
        "PATCH-NOV12-G7-MAP-COVERAGE-INTEGRITY",
    ),
    "G11": (
        "PATCH_2026_11_05_EXECUTION_MATRIX_V1",
        "TBL-G105-G17-2026-11-08",
        "UTA-G105-G17-2026-11-08",
    ),
    "G12": (
        "PATCH_2026_11_05_EXECUTION_MATRIX_V1",
        "PATCH-NOV12-G10.5-EXPLICIT-SEPARATION",
    ),
    "G13": (
        "PATCH_2026_11_05_EXECUTION_MATRIX_V1",
        "PATCH_GATE13_CONTINUITY_V1",
    ),
    "G14": (
        "PATCH_2026_11_05_EXECUTION_MATRIX_V1",
        "PATCH_GATE13_CONTINUITY_V1",
        "UTA-G105-G17-2026-11-08",
    ),
    "G15": (
        "PATCH_2026_11_05_EXECUTION_MATRIX_V1",
        "PATCH_GATE13_CONTINUITY_V1",
    ),
    "G16": (
        "PATCH_2026_11_05_EXECUTION_MATRIX_V1",
        "PATCH_GATE13_CONTINUITY_V1",
        "PATCH_G10_5_G16_COMPARE_V2",
        "PATCH-NOV12-G10.5-EXPLICIT-SEPARATION",
        "PATCH-NOV12-G7-MAP-COVERAGE-INTEGRITY",
    ),
    "G17": (
        "PATCH_2026_11_05_EXECUTION_MATRIX_V1",
        "PATCH_GATE13_CONTINUITY_V1",
        "PATCH_OFFICIAL_SCORERS_V1",
        "PATCH_PROVENANCE_V1",
        "PATCH_START_TIME_V1",
        "PATCH_RECIPIENT_LOCK_V1",
        "PATCH_G10_5_G16_COMPARE_V2",
        "PATCH_HISTORICAL_MULTIVERSION_OCT08_10_V1",
        "TBL-G105-G17-2026-11-08",
        "UTA-G105-G17-2026-11-08",
        "PATCH-NOV12-G10.5-EXPLICIT-SEPARATION",
        "PATCH-NOV12-G0-GOALIE-BRANCH-INTEGRITY",
        "PATCH-NOV12-G7-MAP-COVERAGE-INTEGRITY",
    ),
    "G18": (
        "PATCH_2026_11_05_EXECUTION_MATRIX_V1",
        "PATCH_GATE13_CONTINUITY_V1",
        "PATCH_OFFICIAL_SCORERS_V1",
        "PATCH_PROVENANCE_V1",
        "PATCH_START_TIME_V1",
        "PATCH_RECIPIENT_LOCK_V1",
        "PATCH_HISTORICAL_MULTIVERSION_OCT08_10_V1",
        "PATCH-NOV12-G0-GOALIE-BRANCH-INTEGRITY",
    ),
}

def original_master_patch_binding_audit(registered_gate_bindings):
    """Compare master REQUIREMENTS to claims currently annotated on gates.

    Registered IDs are not functional implementation proof; a gate PASS is
    never obtained from this audit, and no new stop condition is introduced.
    """
    rows = {}
    for gate, required in ORIGINAL_MASTER_REQUIRED_BINDINGS.items():
        registered = set(registered_gate_bindings.get(gate, ()))
        rows[gate] = {
            "requiredCount": len(required),
            "registeredCount": len(registered),
            "missingRequiredBindingIds": sorted(set(required) - registered),
            "registeredIdsCannotProveRuleExecution": True,
        }
    return {
        "source": "ORIGINAL_OPENING_SEASON_MASTER_2026_09_29_ONWARD",
        "masterRequiredBindings": sum(len(v) for v in ORIGINAL_MASTER_REQUIRED_BINDINGS.values()),
        "missingRegistrationCount": sum(len(x["missingRequiredBindingIds"]) for x in rows.values()),
        "byGate": rows,
        "notGateDecisionOrImplementationCertification": True,
        "notASelectionBlocker": True,
    }

assert len(ORIGINAL_MASTER_REQUIRED_BINDINGS) == 20
assert sum(len(v) for v in ORIGINAL_MASTER_REQUIRED_BINDINGS.values()) == 67
