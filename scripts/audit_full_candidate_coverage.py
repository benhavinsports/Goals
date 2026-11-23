"""Audit every official roster candidate across both directions without changing G0 selection.

Read a pregame snapshot JSON and an exported player gate matrix JSON. This
is an independent coverage report, NOT a selector or permission to bypass G0.
"""
import argparse
import json
from pathlib import Path


def census(snapshot, rows):
    output = []
    for game in snapshot.get("games", []):
        gid = str(game["id"])
        for attacker in (game["away"], game["home"]):
            wrapper = (game.get("rosters") or {}).get(attacker) or {}
            players = (wrapper.get("data") or {}).get("players") or []
            for player in players:
                pid = str(player["id"])
                matching = [r for r in rows if str(r.get("gameId")) == gid and
                            str(r.get("playerId")) == pid]
                research = [r for r in rows if str(r.get("gameId")) == gid and
                            str(r.get("playerId", "")).endswith(":" + pid) and
                            str(r.get("playerId", "")).startswith("G0_RESEARCH:" + attacker + ":")]
                output.append({
                    "gameId": gid, "team": attacker, "playerId": pid,
                    "name": player.get("name") or player.get("fullName"),
                    "availability": player.get("availability"),
                    "selectedDirectionGateRows": len(matching),
                    "unselectedDirectionResearchRows": len(research),
                    "inOfficialRoster": True,
                    "hasCanonicalGateTrace": bool(matching),
                    "hasOnlyResearchTrace": bool(research) and not matching,
                    "noPlayerGateTrace": not matching and not research,
                })
    return {"officialRosterEntries": len(output),
            "canonicalTraced": sum(x["hasCanonicalGateTrace"] for x in output),
            "researchOnly": sum(x["hasOnlyResearchTrace"] for x in output),
            "noTrace": sum(x["noPlayerGateTrace"] for x in output),
            "candidates": output}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("pregame_snapshot")
    p.add_argument("gate_matrix")
    p.add_argument("output")
    a = p.parse_args()
    snapshot = json.loads(Path(a.pregame_snapshot).read_text())
    matrix = json.loads(Path(a.gate_matrix).read_text())
    if isinstance(matrix, dict):
        matrix = matrix.get("records") or matrix.get("gates") or []
    if not isinstance(matrix, list):
        raise ValueError("Expected a list of player gate records")
    result = census(snapshot, matrix)
    Path(a.output).write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps({k: v for k, v in result.items() if k != "candidates"}, indent=2))
    return int(result["noTrace"] > 0)


if __name__ == "__main__":
    raise SystemExit(main())
