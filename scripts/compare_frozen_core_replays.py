"""Compare OLD and REPAIRED engines using identical frozen pregame inputs.

Inputs are the ACTUAL two outputs of scripts/replay_historical_season.py:
    python -m scripts.compare_frozen_core_replays \
      old_selection.jsonl old_grades.jsonl \
      repaired_selection.jsonl repaired_grades.jsonl comparison.json

Selection rows never include postgame knowledge. Postgame-grade rows carry the
SHA256 of their exact corresponding selection-ledger line. Every official goal
and card is independently validated. Tests/builds are not win evidence.
"""
import argparse
import hashlib
import json
from pathlib import Path


def read_ledger(path, keep_line_digest=False):
    rows = {}
    with Path(path).open(encoding="utf-8") as stream:
        for line in stream:
            if not line.strip():
                continue
            item = json.loads(line)
            date = item["date"]
            if date in rows:
                raise ValueError(f"Duplicate slate in {path}: {date}")
            rows[date] = {"payload": item,
                          "lineSha256": hashlib.sha256(line.encode("utf-8")).hexdigest()}
    return rows


def card_legs(selection):
    card = (selection.get("engineResult") or {}).get("card") or {}
    legs = card.get("current_legs") or []
    if len(legs) not in (2, 3):
        return None
    game_ids = [str(x["gameId"]) for x in legs]
    if len(set(game_ids)) != len(legs):
        return None
    keys = [(str(x["gameId"]), str(x["playerId"])) for x in legs]
    return keys


def verified_grade(selection_entry, grade_entry):
    if not selection_entry or not grade_entry:
        return "UNVERIFIED"
    select = selection_entry["payload"]
    grade_row = grade_entry["payload"]
    if (grade_row.get("selectionRowSha256") != selection_entry["lineSha256"]
        or grade_row.get("selectionStatus") != select.get("status")):
        return "GRADE_SELECTION_SHA_MISMATCH"
    if select.get("status") != "REPLAYED":
        return "NOT_REPLAYED"
    if (select.get("gateCertification") or {}).get(
            "selectedCoreOnlyFullyCertified") is not True:
        return "NOT_SOURCE_CERTIFIED"
    keys = card_legs(select)
    if keys is None:
        return "NO_VALID_CORE"
    card = select["engineResult"]["card"]
    if (grade_row.get("cardId") != card.get("card_id") or
        grade_row.get("fingerprint") != card.get("fingerprint")):
        return "CARD_IDENTITY_MISMATCH"
    grade = grade_row.get("grade") or {}
    if grade.get("status") != "GRADED_FINAL_BOXSCORES":
        return "NOT_OFFICIALLY_GRADED"
    result = grade.get("playerResults")
    if not isinstance(result, list) or len(result) != len(keys):
        return "OFFICIAL_RESULTS_INCOMPLETE"
    observed = {}
    for entry in result:
        key = (str(entry.get("gameId")), str(entry.get("playerId")))
        goals = entry.get("goals")
        if (key in observed or type(goals) is not int or goals < 0 or
            not str(entry.get("sourceUrl") or "").startswith(
                "https://api-web.nhle.com/")):
            return "OFFICIAL_RESULTS_UNVERIFIED"
        if entry.get("result") != ("HIT" if goals else "MISS"):
            return "OFFICIAL_RESULTS_INCONSISTENT"
        observed[key] = goals
    if set(observed) != set(keys):
        return "OFFICIAL_RESULTS_WRONG_PLAYERS"
    hits = sum(value > 0 for value in observed.values())
    expected = "WIN" if hits == len(keys) else "LOSS"
    if (grade.get("legs") != len(keys) or grade.get("hits") != hits or
        grade.get("result") != expected):
        return "GRADE_MATH_INCONSISTENT"
    return expected


def compare(old_selections, old_grades, new_selections, new_grades):
    days = sorted(set(old_selections) | set(new_selections))
    rows = []
    for day in days:
        old_entry, new_entry = old_selections.get(day), new_selections.get(day)
        if not old_entry or not new_entry:
            rows.append({"date": day, "comparison": "MISSING_ONE_ENGINE"})
            continue
        a, b = old_entry["payload"], new_entry["payload"]
        identical = (a.get("snapshotSha256") and
                     a.get("snapshotSha256") == b.get("snapshotSha256") and
                     a.get("evidenceDbSha256") and
                     a.get("evidenceDbSha256") == b.get("evidenceDbSha256") and
                     a.get("cutoff") == b.get("cutoff") and
                     a.get("stage") == b.get("stage") and
                     a.get("inputInventory") == b.get("inputInventory"))
        if not identical:
            rows.append({"date": day, "comparison": "NOT_IDENTICAL_AS_OF_INPUTS"})
            continue
        a_grade = verified_grade(old_entry, old_grades.get(day))
        b_grade = verified_grade(new_entry, new_grades.get(day))
        ak, bk = card_legs(a), card_legs(b)
        rows.append({
            "date": day, "comparison": "COMPARABLE_FROZEN_INPUTS",
            "oldCore": ak, "repairedCore": bk,
            "selectionChanged": ak != bk,
            "oldGrade": a_grade, "repairedGrade": b_grade,
            "officiallyPaired": a_grade in ("WIN", "LOSS") and
                                b_grade in ("WIN", "LOSS")})
    same_input = [row for row in rows
                  if row["comparison"] == "COMPARABLE_FROZEN_INPUTS"]
    official_pairs = [row for row in same_input if row["officiallyPaired"]]
    ow = sum(row["oldGrade"] == "WIN" for row in official_pairs)
    nw = sum(row["repairedGrade"] == "WIN" for row in official_pairs)
    return {
        "samePregameInputSlates": len(same_input),
        "independentlyOfficiallyGradedPairs": len(official_pairs),
        "changedCoreSelections": sum(x["selectionChanged"] for x in same_input),
        "oldWins": ow, "oldLosses": len(official_pairs) - ow,
        "repairedWins": nw, "repairedLosses": len(official_pairs) - nw,
        "observedPairedWinImprovement": (nw > ow) if official_pairs else None,
        "comparisonCannotClaimImprovementWithoutOfficialPairs": True,
        "gradesOnly3of3AsWinForCore3": True,
        "rows": rows,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("old_selection", "old_grades", "repaired_selection",
                 "repaired_grades", "output"):
        parser.add_argument(name)
    args = parser.parse_args()
    results = compare(read_ledger(args.old_selection),
                      read_ledger(args.old_grades),
                      read_ledger(args.repaired_selection),
                      read_ledger(args.repaired_grades))
    Path(args.output).write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({key: value for key, value in results.items() if key != "rows"}, indent=2))
    return 0 if results["independentlyOfficiallyGradedPairs"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
