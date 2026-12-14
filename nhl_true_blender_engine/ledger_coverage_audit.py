"""Field-level coverage and event reconciliation for evidence-backed Ledger cards.

This is platform QA only. It does not infer missing facts, modify evidence, or alter Blender gates.
"""
from collections import Counter
from datetime import datetime


REQUIRED_SCOUTING = (
    "shooterArchetype", "goalieTarget", "finishingAction", "edgeArea",
    "opportunityOrigin", "delivery", "defensiveBreakdown", "providerOriginZone",
)
EXTERNAL_GROUPS = (
    "edge_skater", "edge_goalie", "moneypuck_skater", "moneypuck_goalie",
    "lineup", "deployment", "goalie_start",
)


def _valid_time(value):
    try:
        parsed = datetime.fromisoformat(value)
        return parsed.utcoffset() is not None
    except (TypeError, ValueError):
        return False


def _state_for_scouting(field, role, profile):
    coverage = profile.get("scouting_coverage", {}).get(field, {})
    backed = int(coverage.get("source_backed", 0) or 0)
    disputed = int(coverage.get("disputed", 0) or 0)
    undocumented = int(coverage.get("not_documented", 0) or 0)
    sample = coverage.get("sample_status")
    if disputed:
        return "conflicting"
    if backed:
        return "populated"
    if sample == "no_credited_goal_sample":
        return "not_applicable"
    if undocumented:
        return "not_collected"
    return "not_collected"


def _profile_role_state(role, card, profile):
    if role == "skater":
        hand = card.get("official_handedness")
        hand_ok = isinstance(hand, dict) and hand.get("hand") in ("L", "R") and _valid_time(hand.get("observed_at", card.get("handedness_observed_at", "")))
        # The existing ledger may not expose observed_at on handedness receipts;
        # retain the fact but label freshness as unavailable rather than inventing a timestamp.
        hand_state = "populated" if isinstance(hand, dict) and hand.get("hand") in ("L", "R") else "not_collected"
        return {
            "identity": "populated" if card.get("name") else "not_collected",
            "position": "populated" if card.get("position") else "not_collected",
            "handedness": hand_state,
            "credited_goal_events": "populated" if profile.get("event_ids") else "verified_zero",
        }
    return {
        "identity": "populated" if card.get("name") else "not_collected",
        "position": "populated" if card.get("position") else "not_collected",
        "credited_goal_concessions": "populated" if profile.get("event_ids") else "verified_zero",
    }


def audit(preview):
    """Return deterministic per-role field states plus cross-card event QA."""
    cards = preview.get("cards", {})
    events = preview.get("events", {})
    if not isinstance(cards, dict) or not isinstance(events, dict):
        raise ValueError("Preview must contain card and event mappings")
    issues, state_counts = [], Counter()
    event_links = Counter()
    role_rows = {}
    for pid, card in sorted(cards.items()):
        roles = card.get("roles", {})
        for role, profile in sorted(roles.items()):
            if role not in ("skater", "goalie"):
                issues.append({"kind":"unknown_role","player_id":pid,"role":role})
                continue
            states = _profile_role_state(role, card, profile)
            for field in REQUIRED_SCOUTING:
                states[field] = _state_for_scouting(field, role, profile)
            context = card.get("external_context", {})
            for group in EXTERNAL_GROUPS:
                group_data = context.get(group)
                if group_data is None:
                    states[group] = "not_collected"
                else:
                    status = group_data.get("status")
                    states[group] = "populated" if status == "documented" and group_data.get("receipts") else (
                        "unavailable" if status in ("unavailable", "conflicting") else "not_collected")
            role_rows[(pid,role)] = states
            for field, state in states.items():
                state_counts[f"{role}.{field}.{state}"] += 1
            ids = profile.get("event_ids", [])
            if len(ids) != len(set(ids)):
                issues.append({"kind":"duplicate_profile_event","player_id":pid,"role":role})
            for event_id in ids:
                event_links[(event_id,role,pid)] += 1
                event = events.get(event_id)
                if event is None:
                    issues.append({"kind":"missing_event_record","player_id":pid,"role":role,"event_id":event_id})
                    continue
                facts = event.get("official_goal", {})
                expected = facts.get("scorer") if role == "skater" else facts.get("goalie")
                if expected != pid:
                    issues.append({"kind":"event_identity_mismatch","player_id":pid,"role":role,"event_id":event_id,"official_entity":expected})
                if event.get("source_archive_verified") is not True:
                    issues.append({"kind":"event_archive_unverified","player_id":pid,"role":role,"event_id":event_id})
    # Every credited goal should link to its scorer; a goalie link is required only when a goalie is credited.
    for event_id, event in sorted(events.items()):
        facts = event.get("official_goal", {})
        scorer, goalie = facts.get("scorer"), facts.get("goalie")
        if scorer and (event_id,"skater",scorer) not in event_links:
            issues.append({"kind":"scorer_profile_link_missing","event_id":event_id,"player_id":scorer})
        if goalie and (event_id,"goalie",goalie) not in event_links:
            issues.append({"kind":"goalie_profile_link_missing","event_id":event_id,"player_id":goalie})
    return {
        "schema_version": 1,
        "season": preview.get("season"),
        "ledger_as_of": preview.get("ledger_as_of"),
        "coverage": {
            "cards": len(cards),
            "role_profiles": len(role_rows),
            "events": len(events),
            "field_state_counts": dict(sorted(state_counts.items())),
            "reconciliation_issues": len(issues),
        },
        "profiles": {
            f"{pid}|{role}": {"player_id":pid,"role":role,"fields":states}
            for (pid,role),states in sorted(role_rows.items())
        },
        "issues": issues,
    }


def main():
    import argparse
    import json
    from pathlib import Path
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("preview", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    result = audit(json.loads(args.preview.read_bytes()))
    with args.output.open("x", encoding="utf-8") as stream:
        stream.write(json.dumps(result, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\\n")
    print(json.dumps(result["coverage"], sort_keys=True))


if __name__ == "__main__":
    main()
