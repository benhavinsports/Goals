"""Read-only decision trace audit. Does not select, eliminate, or rerank players."""
from collections import Counter

if __package__:
    from .core_contract import MAX_CORE, MIN_CORE, core_size_allowed
else:
    from core_contract import MAX_CORE, MIN_CORE, core_size_allowed

def key(row):
    return str(row.get("game_id")), str(row.get("player_id"))

def pairs(rows):
    return {(str(a), str(b)) for a, b in rows}

def audit_decisions(result, ledger, roster):
    trace = result["gate_trace"]
    findings = []
    def flag(gate, code, **detail):
        findings.append(dict(gate=gate, code=code, **detail))
    def records(g):
        return trace[f"G{g}"]["records"]
    def compare(g, code, expected, actual):
        if expected != actual:
            flag(g, code, missing=sorted(expected-actual), unexpected=sorted(actual-expected))
    games = {str(g["game_id"]): g for g in ledger.get("games", [])}
    eligible = set()
    targets = {}
    for row in records(0):
        gid = str(row["game_id"])
        game = games.get(gid, {})
        side = row.get("attacking_side")
        if side in ("home", "away"):
            other = "away" if side == "home" else "home"
            targets[gid] = (str(game.get(f"{side}_team")), str(game.get(f"{other}_goalie")))
            if str(row.get("target_goalie")) != targets[gid][1]:
                flag("G0", "target_identity_mismatch", game_id=gid)
        elif side is not None:
            flag("G0", "invalid_attack_side", game_id=gid)
    for row in records(1):
        gid = str(row["game_id"])
        if gid not in targets or str(row["team"]) != targets[gid][0]:
            flag("G1", "attack_side_mismatch", game_id=gid)
        else:
            game = games[gid]
            side = "home" if str(game.get("home_team")) == targets[gid][0] else "away"
            expected = {str(p) for p in game.get(f"{side}_skater_ids", [])}
            actual = {str(p) for p in row.get("eligible_player_ids", [])}
            compare("G1", "lineup_census_mismatch", {(gid,p) for p in expected}, {(gid,p) for p in actual})
        eligible.update((gid,str(p)) for p in row.get("eligible_player_ids", []))
    advancing = eligible
    counts = {}
    for i in range(2,9):
        gate = f"G{i}"
        rows = records(i)
        seen = Counter(key(r) for r in rows)
        compare(gate, "candidate_handoff_mismatch", advancing, set(seen))
        for p, n in seen.items():
            if n != 1:
                flag(gate, "duplicate_candidate", player=p, count=n)
        for row in rows:
            decision = row.get("decision")
            if decision not in ("PASS","PENDING","ELIMINATED"):
                flag(gate, "invalid_decision", player=key(row))
            if decision == "ELIMINATED" and row.get("advanced"):
                flag(gate, "eliminated_candidate_advanced", player=key(row))
            if decision == "PASS" and not row.get("advanced"):
                flag(gate, "passing_candidate_dropped", player=key(row))
            if i == 3:
                bucket = row.get("hand_position_bucket")
                used = row.get("target_goalie_credited_goals_by_hand_position") or {}
                saved = row.get("saved_permanent_ledger_hand_position_counts") or {}
                if decision == "PASS" and not used.get(bucket, 0):
                    flag(gate, "unsupported_hand_position_pass", player=key(row))
                if decision == "ELIMINATED" and saved.get(bucket, 0):
                    flag(gate, "elimination_conflicts_with_saved_ledger_bucket", player=key(row))
            if i == 4 and decision == "PASS" and not row.get("aligned_mechanisms"):
                flag(gate, "missing_finishing_alignment", player=key(row))
        advancing = {key(r) for r in rows if r.get("advanced")}
        counts[gate] = {"evaluated":len(seen), "advanced":len(advancing)}
    summaries = [r for r in records(9) if "evaluated" in r and "selected" in r]
    if len(summaries) != 1:
        flag("G9", "missing_or_duplicate_collective_summary")
    else:
        s = summaries[0]
        compare("G9", "g8_survivors_not_evaluated", advancing, pairs(s["evaluated"]))
        compare("G9", "candidate_profiles_missing", advancing, {key(p) for p in s.get("candidate_profiles", [])})
        survivors = pairs(s.get("matchup_survivors", []))
        selected = pairs(s.get("selected", []))
        if selected - survivors:
            flag("G9", "selected_outside_matchup_survivors", players=sorted(selected-survivors))
        core = [key(p) for p in result.get("core", [])]
        compare("G10", "core_differs_from_g9_selection", selected, set(core))
        if len(core) != len(set(core)) or len({g for g,p in core}) != len(core):
            flag("G10", "duplicate_player_or_game")
        # Legacy traces without native engine metadata allowed short slates.
        native = result.get("engine") == "unrestricted-g0-g10"
        minimum = MIN_CORE if native else min(MIN_CORE, len(games))
        maximum = min(MAX_CORE, len(games))
        if core and not minimum <= len(core) <= maximum:
            flag("G10", "core_size_contract_mismatch", minimum=minimum,
                 maximum=maximum, actual=len(core))
        if not core and (selected or core_size_allowed(len(survivors))):
            flag("G10", "resolved_matchups_not_published", survivor_count=len(survivors))
        if len(records(10)) != 1 or [str(p) for p in records(10)[0].get("player_ids", [])] != [p for _,p in core]:
            flag("G10", "publication_trace_mismatch")
    return {"status":"DISCREPANCIES" if findings else "TRACE_CHECKS_PASS",
            "scope":"candidate continuity, identity, selected ledger assertions and publication; not full semantic evidence proof or prediction certainty",
            "gate_counts":counts, "findings":findings}
