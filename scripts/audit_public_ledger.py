"""Validate the public ledger contract without running selection or modifying cards."""
import argparse
from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
from urllib.parse import urlsplit

from nhl_true_blender_engine.player_ledger_snapshot_review import FIELDS, load_live_all
from nhl_true_blender_engine.player_ledger_resolutions import apply_resolution, active_summary, load_resolutions
from nhl_true_blender_engine.player_ledger_conflicts import attach as attach_field_reviews
from nhl_true_blender_engine.player_ledger_conflicts import index as index_field_reviews

PARTS = {
    "goalies": "goalieId",
    "skaters": "shooterId",
}


def ident(event):
    return str(event["gameId"]), str(event["eventId"])


def url(value):
    return isinstance(value, str) and urlsplit(value).scheme == "https" and bool(urlsplit(value).hostname)


def identity_matches(a, b):
    return (all(str(a.get(k) or "") == str(b.get(k) or "") for k in ("shooterId", "goalieId"))
            and all(a.get(k) == b.get(k) for k in ("emptyNet", "period", "timeInPeriod")))


def named_field(value, source=None, observed_at=None):
    return {
        "state": "source_backed" if value and source else "present_without_field_receipt" if value else "unverified",
        "value": value if value else None,
        "source": source,
        "observed_at": observed_at,
    }

def applicable_field(value, source=None, observed_at=None, applicable=True):
    result = named_field(value, source, observed_at)
    if not applicable and not value:
        result.update(state="not_applicable", value=None, source=None, observed_at=None)
    return result


def latest_observation(rows):
    return max(rows or [], key=lambda row: str(row.get("published_at") or row.get("snapshot_as_of") or ""), default={})


def audit(snapshot, disputes=None, resolutions=None, dated_index=None):
    generated = snapshot["generated_at"]
    season = str(snapshot["official_season_coverage"]["season"])
    failures, roles = [], []
    official, joined = {}, {}
    field_states = {f: Counter() for f in FIELDS}
    provenance = {}
    review_index, review_summary = index_field_reviews(disputes or {})
    for kind, owner_key in PARTS.items():
        official[kind], joined[kind] = {}, {}
        for pid, card in sorted(snapshot[kind].items()):
            if str(card.get("player_id")) != pid or not card.get("name") or card.get("name_source") == "unresolved":
                failures.append({"problem": "card_identity", "role": kind, "id": pid})
            for field, destination in (("official_goal_events", official), ("joined_goal_events", joined)):
                for event in card.get(field, []):
                    k = ident(event)
                    if field == "joined_goal_events" and not k[0].startswith(season[:4] + "02"):
                        continue
                    if str(event.get(owner_key)) != pid or k in destination[kind]:
                        failures.append({"problem": "event_owner_or_duplicate", "role": kind, "id": pid, "event": k, "view": field})
                    destination[kind][k] = event
    applied=[]
    for r in resolutions or []:
        k=tuple(r["key"]); field=r["field"]; expected_reviews=review_index.get(k)
        rebuilt=[]
        for view in (official,joined):
            for role in PARTS:
                actual=view[role].get(k[:2])
                if not actual or not expected_reviews or field not in FIELDS:
                    continue
                reconstructed=dict(actual)
                for f in (field,FIELDS[field],field+"PublishedAt"):
                    reconstructed.pop(f,None)
                attach_field_reviews(reconstructed,review_index)
                expected=apply_resolution(reconstructed,r,dated_index or {},as_of=generated)
                if expected is reconstructed or any(expected.get(f)!=actual.get(f) for f in (
                    field,FIELDS[field],field+"PublishedAt","field_reviews","field_conflicts","field_review_status")):
                    continue
                rebuilt.append(expected)
        if len(rebuilt)!=4 or any(e["field_reviews"]!=rebuilt[0]["field_reviews"] for e in rebuilt):
            failures.append({"problem":"dated_resolution_invalid_or_incomplete","event":k,"field":field})
            continue
        prior=next(v for v in expected_reviews if v["field"]==field and not v["resolved"])
        applied.append((r,prior))
        review_index[k]=rebuilt[0]["field_reviews"]
    review_summary=active_summary(review_summary,applied)
    if applied and snapshot.get("field_review_summary")!=review_summary:
        failures.append({"problem":"dated_resolution_summary_mismatch"})
    dispute_keys = {
        (*key, review["field"]): review
        for key, reviews in review_index.items()
        for review in reviews
        if not review["resolved"]
    }
    shared_ids = sorted(snapshot["skaters"].keys() & snapshot["goalies"].keys())
    for pid in shared_ids:
        scoring_view = snapshot["skaters"][pid]
        if scoring_view.get("position") != "G" or not scoring_view.get("official_goal_events"):
            failures.append({"problem": "unexpected_dual_role_card", "id": pid})
    episodes = []
    for k, src in sorted(official["skaters"].items()):
        if src.get("source") != f"https://api-web.nhle.com/v1/gamecenter/{k[0]}/play-by-play":
            failures.append({"problem": "official_goal_source_mismatch", "event": k})
        shot = joined["skaters"].get(k)
        goalie = joined["goalies"].get(k)
        goalie_source = official["goalies"].get(k)
        empty = src.get("emptyNet")
        if not isinstance(empty, bool):
            failures.append({"problem": "empty_net_unknown", "event": k})
        if not shot or not identity_matches(shot, src):
            failures.append({"problem": "official_shooter_mismatch", "event": k})
        if empty is False:
            if not goalie or not goalie_source or any(not identity_matches(x, src) for x in (goalie, goalie_source)):
                failures.append({"problem": "official_goalie_mirror_mismatch", "event": k})
        elif goalie is not None or goalie_source is not None:
            failures.append({"problem": "empty_net_in_goalie_ledger", "event": k})
        states = {}
        exact_identity = (k[0], k[1], str(src.get("shooterId") or ""), str(src.get("goalieId") or ""))
        for f, source_key in FIELDS.items():
            value, receipt = (shot or {}).get(f), (shot or {}).get(source_key)
            if empty is False and ((goalie or {}).get(f), (goalie or {}).get(source_key)) != (value, receipt):
                failures.append({"problem": "annotation_mirror", "event": k, "field": f})
            state = named_field(value, receipt if url(receipt) else None, (shot or {}).get("observed_at"))
            if empty and f == "goalieTarget":
                state = named_field(None) | {"state": "not_applicable"}
            if (*exact_identity, f) in dispute_keys:
                state.update(state="conflicting", conflict=dispute_keys[*exact_identity, f]["event_id"])
            states[f] = state
            field_states[f][state["state"]] += 1
        provenance[k] = states
        episodes.append({
            "game_id": k[0], "event_id": k[1], "date": src.get("date"),
            "shooter": src.get("shooterId"), "goalie": src.get("goalieId"), "empty_net": empty,
            "official_record": src.get("source"), "fields": states,
            "field_reviews": (shot or {}).get("field_reviews", []),
            "field_conflicts": (shot or {}).get("field_conflicts", []),
        })
    if len(episodes) != snapshot["official_season_coverage"]["credited_goals"]:
        failures.append({"problem": "official_goal_count"})
    if set(joined["skaters"]) != set(official["skaters"]):
        failures.append({"problem": "season_shooter_event_set"})
    eligible_goalie = {k for k, x in official["skaters"].items() if x.get("emptyNet") is False}
    if set(joined["goalies"]) != eligible_goalie or set(official["goalies"]) != eligible_goalie:
        failures.append({"problem": "season_goalie_event_set"})

    # Every frozen review must be present on both player mirrors and both
    # event views, joined by game, event, credited scorer and credited goalie.
    for review_key, reviews in review_index.items():
        game_id, event_id, shooter_id, goalie_id = review_key
        event_key = (game_id, event_id)
        source_event = official["skaters"].get(event_key)
        if (not source_event or str(source_event.get("shooterId") or "") != shooter_id
                or str(source_event.get("goalieId") or "") != goalie_id):
            failures.append({"problem": "field_review_official_event_identity_mismatch", "event": review_key})
            continue
        for view_name, view in (("official", official), ("joined", joined)):
            for kind in PARTS:
                event = view[kind].get(event_key)
                exact = event and (
                    str(event.get("gameId") or ""), str(event.get("eventId") or ""),
                    str(event.get("shooterId") or ""), str(event.get("goalieId") or ""),
                ) == review_key
                if not exact or event.get("field_reviews") != reviews:
                    failures.append({
                        "problem": "field_review_mirror_attachment",
                        "view": view_name, "role": kind, "event": review_key,
                    })

    for kind in PARTS:
        for pid, card in sorted(snapshot[kind].items()):
            scout = card.get("scouting") or {}
            permanent = card.get("permanent") or {}
            hand = card.get("official_handedness") or {}
            profile_identity = card.get("profile_identity_evidence") or {}
            edge = scout.get("edge") or permanent.get("latest_goalie_edge_zone_profile") or {}
            ids = sorted({ident(r) for r in card.get("official_goal_events", [])})
            counts = {f: dict(Counter(provenance[k][f]["state"] for k in ids if k in provenance)) for f in FIELDS}
            s = snapshot["source_inventory"]
            active = card.get("active_season_profile") is True
            edge_status = card.get("edge_recovery_status") or {}
            no_shot_sample = edge_status.get("status") == "NO_SHOTS_ON_GOAL_IN_VERIFIED_SAMPLE"
            lineup_rows = card.get("lineup_observations") or []
            deployment_rows = card.get("deployment_observations") or []
            goalie_start_rows = card.get("goalie_start_observations") or []
            lineup_latest = latest_observation(lineup_rows)
            deployment_latest = latest_observation(deployment_rows)
            goalie_start_latest = latest_observation(goalie_start_rows)
            actual_usage = card.get("official_game_usage") or []
            actual_starts = [row for row in actual_usage if row.get("role") == "goalie" and row.get("starter") is True and url(row.get("source"))]
            latest_actual = max(actual_starts, key=lambda row: (row.get("date") or "", row.get("game_id") or ""), default={})
            roster_history = card.get("official_roster_history") or []
            roster_latest = max(roster_history, key=lambda row: str(row.get("last_observed_date") or ""), default={})
            roster_source = roster_latest.get("source")
            fields = {
                "identity": named_field(card.get("name"), card.get("name_source"), s.get("permanent_profiles_as_of") if card.get("name_source") == "permanent_profile" else None),
                "position": named_field(card.get("position"), profile_identity.get("source") if profile_identity.get("positionCode") == card.get("position") else card.get("name_source"), profile_identity.get("retrieved_at")),
                "current_team": applicable_field(card.get("team"), card.get("name_source"), applicable=(active or bool(card.get("team")))),
                "season_teams": applicable_field(card.get("teams"), "published profile team list", applicable=(active or bool(card.get("teams")))),
                "team_history": named_field(roster_history or scout.get("team_history") or permanent.get("team_history"), roster_source, roster_latest.get("last_observed_date")),
                "shoots_or_catches": named_field(hand.get("hand"), hand.get("source"), profile_identity.get("retrieved_at") if hand.get("source") == profile_identity.get("source") else None),
                "edge_zones": applicable_field(len(edge.get("areas") or {}), edge.get("source"), edge.get("observed_at") or edge.get("published_at") or edge.get("date"), applicable=active and not no_shot_sample),
                "moneypuck_splits": applicable_field(len((card.get("moneypuck") or {}).get("situations", {})), s.get("moneypuck_source"), s.get("moneypuck_observed_at"), applicable=active),
                "lineup": applicable_field(len(lineup_rows), lineup_latest.get("source"), lineup_latest.get("published_at"), applicable=(active and kind == "skaters" and card.get("position") != "G")),
                "deployment": applicable_field(len(deployment_rows), deployment_latest.get("source"), deployment_latest.get("published_at"), applicable=(active and kind == "skaters" and card.get("position") != "G")),
                "goalie_start": applicable_field(len(actual_starts) or len(goalie_start_rows), latest_actual.get("source") or goalie_start_latest.get("source") or goalie_start_latest.get("lineup_source"), latest_actual.get("date") or goalie_start_latest.get("published_at"), applicable=(kind == "goalies" and active)),
                "actual_game_usage": applicable_field(len(actual_usage), actual_usage[0].get("source") if actual_usage else None, actual_usage[0].get("date") if actual_usage else None, applicable=active),
                "aliases": named_field(scout.get("aliases") or permanent.get("aliases")),
                "position_history": named_field(roster_history or scout.get("position_history") or permanent.get("position_history"), roster_source, roster_latest.get("last_observed_date")),
            }
            if no_shot_sample and fields["edge_zones"]["state"] == "not_applicable":
                fields["edge_zones"].update(source=edge_status.get("verification_source"),
                                            observed_at=edge_status.get("observed_at"),
                                            reason=edge_status.get("reason"))
            roles.append({"role": kind, "player_id": pid, "name": card.get("name"),
                          "active_season_profile": card.get("active_season_profile") is True,
                          "fields": fields, "credited_goal_sample": len(ids), "event_field_states": counts,
                          "field_reviews": sum(len(e.get("field_reviews", [])) for e in card.get("joined_goal_events", [])),
                          "open_field_conflicts": sum(len(e.get("field_conflicts", [])) for e in card.get("joined_goal_events", []))})
    return {"schema_version": 1, "season": season, "generated_at": generated,
            "sources": {k: snapshot.get(k) for k in ("source_inventory", "official_season_coverage", "season_recap_coverage", "goal_clip_coverage", "goal_clip_review_queue_coverage", "official_game_usage_coverage")},
            "technical_integrity": "pass" if not failures else "fail", "failures": failures,
            "profile_totals": dict(Counter(row["role"] for row in roles)),
            "profile_field_states": {kind: {f: dict(Counter(r["fields"][f]["state"] for r in roles if r["role"] == kind)) for f in next(r for r in roles if r["role"] == kind)["fields"]} if any(r["role"]==kind for r in roles) else {} for kind in PARTS},
            "profile_rows": roles, "event_field_states": {f: dict(c) for f,c in field_states.items()},
            "distinct_nhl_player_ids": len(roles) - len(shared_ids), "goalies_with_credited_scoring_cards": shared_ids,
            "credited_goals": len(episodes), "goalie_eligible_events": len(eligible_goalie),
            "open_conflict_fields_in_frozen_review": review_summary.get("by_scope", {}).get("frozen", {}).get("open", 0),
            "open_conflict_fields_in_live_review": review_summary.get("by_scope", {}).get("live", {}).get("open", 0),
            "open_conflict_fields_total": review_summary.get("open", 0),
            "field_review_summary": review_summary, "event_rows": episodes}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("snapshot", type=Path)
    p.add_argument("output", type=Path)
    p.add_argument("--disputes", type=Path, default=Path("data/ledger-dec14-conflict-register.json"))
    p.add_argument("--live-disputes", type=Path, default=Path("data/ledger-live-conflict-register-2026-12-15.json"))
    p.add_argument("--max-age-hours", type=float)
    args = p.parse_args()
    raw = args.snapshot.read_bytes()
    registers = []
    for path in (args.disputes, args.live_disputes):
        if path and path.exists():
            register = json.loads(path.read_bytes())
            if register.get("results"):
                registers.append(register)
    snapshot=json.loads(raw)
    doc = audit(snapshot, {"registers": registers}, load_resolutions(as_of=snapshot["generated_at"]), load_live_all(as_of=snapshot["generated_at"]))
    doc["input"] = {"sha256": hashlib.sha256(raw).hexdigest()}
    args.output.write_text(json.dumps(doc, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n")
    print(json.dumps({k: doc[k] for k in ("generated_at", "technical_integrity", "profile_totals", "credited_goals", "event_field_states", "open_conflict_fields_in_frozen_review", "open_conflict_fields_in_live_review", "open_conflict_fields_total", "field_review_summary")}, sort_keys=True))
    if args.max_age_hours is not None:
        hours = (datetime.now(timezone.utc) - datetime.fromisoformat(doc["generated_at"])).total_seconds() / 3600
        if not -0.25 <= hours <= args.max_age_hours:
            raise SystemExit(f"Public Ledger timestamp outside acceptable age: {hours:.2f} hours")
    if doc["failures"]:
        for issue in doc["failures"][:25]:
            print("Ledger integrity failure: " + json.dumps(issue, sort_keys=True), flush=True)
        raise SystemExit(f"Public Ledger failed {len(doc['failures'])} integrity checks")


if __name__ == "__main__":
    main()
