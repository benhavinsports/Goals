"""NHL EDGE skater goal-origin evidence for G2.

G2 compares a skater's own credited goals by rink-origin area with the
opponent-goalie weakness lane selected at G0. It does not require same-goalie
history, recap wording, shot-volume ranking, or goal-mouth anatomy.
"""
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime
import json
from .nhl_official_inputs import NHL, official_json, utc_now
from .permanent_gate_evidence import normalize_lane

def collect(roster, slate_day=None, fetch=official_json, observed_at=utc_now, workers=8):
    players = sorted({str(p["player_id"]) for p in roster if p.get("player_id")})
    slate_day = slate_day or next((p.get("slate_date") for p in roster if p.get("slate_date")), None) or date.today().isoformat()
    day = date.fromisoformat(slate_day)
    season_start = day.year if day.month >= 9 else day.year - 1
    season = f"{season_start}{season_start + 1}"
    profiles, errors, no_current_season_tracking = {}, {}, {}
    def one(pid):
        url = f"{NHL}/edge/skater-shot-location-detail/{pid}/{season}/2"
        try:
            payload = fetch(url)
            data = payload.get("data", payload) if isinstance(payload, dict) else None
            if not isinstance(data, dict):
                raise ValueError("NHL EDGE skater response not a statistics object")
            player = data.get("player")
            if isinstance(player, dict) and player.get("id") is not None and str(player["id"]) != pid:
                raise ValueError("NHL EDGE skater result player ID mismatch")
            rows = data.get("shotLocationDetails")
            if not isinstance(rows, list):
                raise ValueError("NHL EDGE skater response has no shotLocationDetails")
            areas = {}
            for row in rows:
                if not isinstance(row, dict):
                    continue
                zone = normalize_lane(row.get("area"))
                goals, sog = row.get("goals"), row.get("sog")
                if not zone or type(goals) is not int or type(sog) is not int or goals < 0 or sog < 0 or goals > sog:
                    continue
                areas[zone] = {"goals": goals, "sog": sog, "source": url}
            if not areas:
                raise ValueError("NHL EDGE returned no usable skater goal-origin areas")
            return pid, {
                "playerId": pid, "source": url, "published_at": observed_at(),
                "scope": "NHL_EDGE_SKATER_OWN_GOALS_BY_RINK_ORIGIN",
                "areas": areas, "sourceType": "NHL_EDGE_OFFICIAL_SKATER_GOAL_ORIGIN",
                "status": "AVAILABLE",
            }, None, False
        except Exception as exc:
            message = f"{type(exc).__name__}: {exc}"
            # A 404 is not a zero-goal profile. Verify the official current-season
            # NHL game log before recording a no-tracking placeholder.
            if "404" in message or "not found" in message.lower():
                game_log_url = f"{NHL}/player/{pid}/game-log/{season}/2"
                try:
                    log_payload = fetch(game_log_url)
                    log_data = log_payload.get("data", log_payload) if isinstance(log_payload, dict) else None
                    games = log_data.get("gameLog") if isinstance(log_data, dict) else None
                    if isinstance(games, list) and not games:
                        return pid, {
                            "playerId": pid, "source": url, "published_at": observed_at(),
                            "scope": "NHL_EDGE_SKATER_OWN_GOALS_BY_RINK_ORIGIN",
                            "areas": {}, "sourceType": "NHL_EDGE_OFFICIAL_SKATER_GOAL_ORIGIN",
                            "status": "NO_CURRENT_SEASON_TRACKING_DATA",
                            "reason": "Official NHL current-season game log contains no NHL appearances.",
                            "verification_source": game_log_url,
                        }, None, True
                except Exception:
                    pass
            return pid, None, message, False
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for pid, profile, error, not_tracked in pool.map(one, players):
            if profile:
                profiles[pid] = profile
                if not_tracked:
                    no_current_season_tracking[pid] = profile.get("verification_source")
            else:
                errors[pid] = error
    return profiles, {
        "requested": len(players),
        "collected": sum(bool(p.get("areas")) for p in profiles.values()),
        "no_current_season_tracking": no_current_season_tracking,
        "failed": errors,
        "source": "https://api-web.nhle.com/v1/edge/skater-shot-location-detail/{playerId}/" + season + "/2",
    }

def merge_scouting_events(ledger, roster=None):
    """Join saved, dated scouting receipts onto current official goal rows.

    The saved player-indexed ledger is read-only here. It is never replaced by
    a fresh slate-only build; the caller persists the union after this join.
    """
    saved = ledger.get("scouting_ledger") or {}
    as_of_value = ledger.get("as_of")
    try:
        as_of = datetime.fromisoformat(str(as_of_value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        as_of = None

    def event_key(row):
        return tuple(str(row.get(field) or "") for field in
                     ("gameId", "eventId", "shooterId", "goalieId"))

    def usable(row):
        stamp = row.get("published_at")
        try:
            observed = datetime.fromisoformat(str(stamp).replace("Z", "+00:00"))
            return bool(as_of and observed.tzinfo is not None and observed <= as_of)
        except (TypeError, ValueError):
            return False

    def source_for(row, field, source_field):
        if source_field:
            return row.get(source_field)
        if field in ("finishingAction", "goalieTarget", "opportunityOrigin",
                     "delivery", "defensiveBreakdown", "annotation_source"):
            return row.get("annotation_source")
        return row.get("official_source") or row.get("source")

    saved_by_event = {}
    for group, field in (("skaters", "goals"), ("goalies", "concessions")):
        for profile in (saved.get(group) or {}).values():
            for row in profile.get(field, []):
                key = event_key(row)
                if all(key) and usable(row):
                    saved_by_event.setdefault(key, []).append(row)

    specs = (
        ("officialShotType", None, None),
        ("finishingAction", None, None),
        ("goalieTarget", None, None),
        ("opportunityOrigin", None, None),
        ("delivery", None, None),
        ("edgeArea", "edgeAreaSource", None),
        ("shooterArchetype", "shooterArchetypeSource", None),
        ("shooterHandedness", "shooterHandednessSource", "shooterHandednessPublishedAt"),
        ("shooterPosition", None, None),
        ("providerOriginZone", "providerOriginSource", None),
        ("providerOriginRecordId", "providerOriginSource", None),
        ("providerOriginApproximate", "providerOriginSource", None),
        ("defensiveBreakdown", None, None),
        ("shot_origin_xy", None, None),
        ("annotation_source", None, None),
    )
    joined = 0
    conflicts = []
    current_events = ledger.get("historicalOfficialPbpEvents", [])
    for event in current_events:
        key = event_key(event)
        if not all(key):
            continue
        rows = saved_by_event.get(key, [])
        if not rows:
            continue
        source_receipts = event.setdefault("saved_ledger_annotation_sources", {})
        for field, source_field, timestamp_field in specs:
            candidates = {}
            for row in rows:
                value = row.get(field)
                if value in (None, "", [], {}):
                    continue
                source = source_for(row, field, source_field)
                published_at = (row.get(timestamp_field) if timestamp_field else None) or row.get("published_at")
                try:
                    observed = datetime.fromisoformat(str(published_at).replace("Z", "+00:00"))
                except (TypeError, ValueError):
                    continue
                if (not source or not source.startswith("https://") or not as_of
                        or observed.tzinfo is None or observed > as_of):
                    continue
                value_key = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
                candidates.setdefault(value_key, {"value": value, "receipts": []})
                receipt = {"source": source, "published_at": published_at}
                if receipt not in candidates[value_key]["receipts"]:
                    candidates[value_key]["receipts"].append(receipt)

            if not candidates:
                continue
            existing = event.get(field)
            if existing not in (None, "", [], {}):
                existing_key = json.dumps(existing, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
                if existing_key not in candidates or len(candidates) > 1:
                    conflicts.append({"gameId": key[0], "eventId": key[1], "field": field,
                                      "current_value": existing,
                                      "saved_values": [item["value"] for item in candidates.values()]})
                else:
                    receipts = sorted(candidates[existing_key]["receipts"],
                                      key=lambda item: item["published_at"])
                    source_receipts[field] = receipts
                    best = receipts[-1]
                    if source_field and not event.get(source_field):
                        event[source_field] = best["source"]
                    if timestamp_field and not event.get(timestamp_field):
                        event[timestamp_field] = best["published_at"]
                continue

            if len(candidates) != 1:
                conflicts.append({"gameId": key[0], "eventId": key[1], "field": field,
                                  "saved_values": [item["value"] for item in candidates.values()]})
                continue

            item = next(iter(candidates.values()))
            receipts = sorted(item["receipts"], key=lambda receipt: receipt["published_at"])
            best = receipts[-1]
            event[field] = item["value"]
            if source_field and not event.get(source_field):
                event[source_field] = best["source"]
            if timestamp_field and not event.get(timestamp_field):
                event[timestamp_field] = best["published_at"]
            source_receipts[field] = receipts
            joined += 1
        if not source_receipts:
            event.pop("saved_ledger_annotation_sources", None)

    ledger["scouting_join_conflicts"] = conflicts
    unique_events = {key for key in saved_by_event}
    return {
        "scouting_players": len(saved.get("skaters", {})),
        "scouting_goal_events": len(unique_events),
        "event_fields_joined": joined,
        "event_fields_conflicted": len(conflicts),
        "as_of": saved.get("as_of"),
    }
