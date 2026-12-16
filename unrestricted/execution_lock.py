"""Live execution identity guard. No scoring or candidate decisions."""
import ast
from datetime import date, datetime
from hashlib import sha256
from pathlib import Path
from zoneinfo import ZoneInfo

ENGINE = "unrestricted-g0-g10"
VERSION = "unrestricted-g0-g10-only-2026-12-16"
GATES = ("Target selection", "Eligible population", "Shooter archetype", "Handedness",
         "Finishing mechanism", "Deployment", "Defensive interaction", "Puck creation",
         "Finishing ownership", "Collective resolution", "Core assembly")
ROOT = Path(__file__).resolve().parents[1]
RUNNER = ROOT / "unrestricted" / "run_g0_g10.py"


def assert_live_date(day, *, now=None):
    current = (now or datetime.now(ZoneInfo("America/New_York"))).astimezone(
        ZoneInfo("America/New_York")).date().isoformat()
    if date.fromisoformat(day).isoformat() != current:
        raise ValueError(f"Live Blender requires today's Eastern slate ({current}); got {day}. "
                         "Use the separate frozen-input replay for historical research.")


def verify_runner(path):
    path = Path(path).resolve()
    if path != RUNNER.resolve():
        raise RuntimeError("Unauthorized Blender runner: use unrestricted/run_g0_g10.py")
    source = path.read_bytes()
    tree = ast.parse(source)
    declarations = [node.value for node in tree.body if isinstance(node, ast.Assign)
                    and any(isinstance(t, ast.Name) and t.id == "GATES" for t in node.targets)]
    if len(declarations) != 1 or ast.literal_eval(declarations[0]) != GATES:
        raise RuntimeError("Blender version mismatch: authorized G0-G10 sequence required")
    return {"version": VERSION, "engine": ENGINE, "runner": "unrestricted/run_g0_g10.py",
            "runner_sha256": sha256(source).hexdigest()}


def verify_result(result, day, mode, receipt):
    trace = result.get("gate_trace") or {}
    expected = {f"G{i}": name for i, name in enumerate(GATES)}
    if (result.get("engine") != ENGINE or result.get("date") != day
            or result.get("stage") != mode or set(trace) != set(expected)
            or any(trace[key].get("responsibility") != name for key, name in expected.items())):
        raise RuntimeError("Unauthorized or stale Blender output: engine/date/stage/gate identity mismatch")
    # Version identity only. Do not evaluate, block, rerank or replace any player.
    result["execution_version_receipt"] = dict(receipt)
