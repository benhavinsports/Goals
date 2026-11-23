"""Compare two independently replayed, frozen pregame Core ledgers.

Each JSONL row must include date, status, engineResult.card.current_legs and
a separate grade.status (WIN/LOSS), or grade.goalsByLeg as 0/1 booleans.
Never grade using information in the pregame selection ledger.
"""
import argparse
import json
from pathlib import Path


def load(path):
    out = {}
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        day = row["date"]
        if day in out:
            raise ValueError(f"Duplicate date in {path}: {day}")
        out[day] = row
    return out


def grade(row):
    value = row.get("grade") or {}
    if isinstance(value, str):
        value = {"status": value}
    if value.get("status") in ("WIN", "LOSS"):
        return value["status"]
    legs = value.get("goalsByLeg")
    if isinstance(legs, list) and len(legs) == 3 and all(type(x) in (bool, int) and x in (0, 1) for x in legs):
        return "WIN" if all(legs) else "LOSS"
    return "UNVERIFIED"


def signature(row):
    card = (row.get("engineResult") or {}).get("card") or {}
    legs = card.get("current_legs") or []
    return sorted((str(x["gameId"]), str(x["playerId"])) for x in legs)


def compare(old, repaired):
    dates = sorted(set(old) | set(repaired))
    rows = []
    for day in dates:
        a, b = old.get(day), repaired.get(day)
        if a is None or b is None:
            rows.append({"date": day, "comparison": "MISSING_ONE_SIDE"})
            continue
        if (a.get("snapshotSha256") != b.get("snapshotSha256") or
            a.get("evidenceDbSha256") != b.get("evidenceDbSha256") or
            a.get("cutoff") != b.get("cutoff") or
            a.get("stage") != b.get("stage") or
            not a.get("snapshotSha256") or not a.get("evidenceDbSha256")):
            rows.append({"date": day, "comparison": "NOT_IDENTICAL_FROZEN_INPUTS"})
            continue
        old_card, new_card = signature(a), signature(b)
        old_grade, new_grade = grade(a), grade(b)
        rows.append({"date": day, "comparison": "COMPARABLE",
                     "oldCore": old_card, "repairedCore": new_card,
                     "oldGrade": old_grade, "repairedGrade": new_grade,
                     "changedSelection": old_card != new_card})
    comparable = [x for x in rows if x["comparison"] == "COMPARABLE"]
    verified = [x for x in comparable if x["oldGrade"] != "UNVERIFIED"
                and x["repairedGrade"] != "UNVERIFIED"]
    return {"slatesCompared": len(comparable),
            "slatesWithVerifiedGrades": len(verified),
            "changedSelections": sum(x["changedSelection"] for x in comparable),
            "oldWins": sum(x["oldGrade"] == "WIN" for x in verified),
            "repairedWins": sum(x["repairedGrade"] == "WIN" for x in verified),
            "improvementProven": bool(verified) and
                sum(x["repairedGrade"] == "WIN" for x in verified) >
                sum(x["oldGrade"] == "WIN" for x in verified),
            "rows": rows}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("old")
    p.add_argument("repaired")
    p.add_argument("output")
    args = p.parse_args()
    result = compare(load(args.old), load(args.repaired))
    Path(args.output).write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({k: v for k, v in result.items() if k != "rows"}, indent=2))
    return 0 if result["slatesWithVerifiedGrades"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
