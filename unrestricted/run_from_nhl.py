"""Join a dated NHL collection to independent pregame evidence, then run G0–G10.

The source file documents observations, not selections. Neither this command
nor the evidence file can designate a Core. The selection runner alone does.
"""
from __future__ import annotations

import argparse
from datetime import date, datetime
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
from urllib.request import Request
from tempfile import TemporaryDirectory
from concurrent.futures import ThreadPoolExecutor

if __package__:
    from .nhl_official_inputs import NHL, collect, utc_now, official_json, open_public
    from .nhl_projected_lineups import projected_games
    from .execution_lock import assert_live_date, verify_runner, verify_result
else:
    from nhl_official_inputs import NHL, collect, utc_now, official_json, open_public
    from nhl_projected_lineups import projected_games
    from execution_lock import assert_live_date, verify_runner, verify_result

ANNOTATIONS = {
    "providerOriginZone", "providerOriginSource", "providerOriginRecordId", "providerOriginApproximate",
    "shooterArchetype", "shooterArchetypeSource", "edgeArea", "edgeAreaSource",
    "finishingAction", "goalieTarget", "opportunityOrigin", "defensiveBreakdown", "delivery",
    "edgeArea", "edgeAreaSource", "shooterArchetype", "shooterArchetypeSource",
}


def instant(value):
    if not isinstance(value, str):
        raise ValueError("missing observation timestamp")
    result = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if result.tzinfo is None:
        raise ValueError("observation timestamp has no timezone")
    return result


def usable(row, as_of):
    return bool(row.get("source") and instant(row.get("published_at")) <= as_of)


def restrict_to_future_games(capture, games, roster, as_of):
    """Freeze started games and keep a complete projected snapshot of future games only."""
    cutoff = instant(as_of)
    schedule = []
    frozen = []
    for game in capture.get("official_schedule", []):
        game_id = str(game.get("game_id") or "")
        state = str(game.get("game_state") or "").upper()
        try:
            future = instant(game.get("start_utc")) > cutoff and state in {"FUT", "PRE"}
        except (TypeError, ValueError):
            future = False
        if future:
            schedule.append(game)
        else:
            frozen.append(game_id)
    allowed = {str(game["game_id"]) for game in schedule}
    filtered_games = [row for row in games if str(row.get("game_id") or "") in allowed]
    filtered_roster = [row for row in roster if str(row.get("game_id") or "") in allowed]
    result = dict(capture)
    result["official_schedule"] = schedule
    result["scheduled_game_ids"] = sorted(allowed)
    result["observed_at"] = as_of
    result["frozen_game_ids"] = sorted(x for x in frozen if x)
    return result, filtered_games, filtered_roster


def build_ledger(capture, evidence, mode):
    as_of = instant(capture["observed_at"])
    slate_day = capture["date"]
    if evidence and (evidence.get("date") != slate_day or evidence.get("mode") != mode):
        raise ValueError("evidence snapshot slate date/stage does not match the requested run")
    games_by_id = {str(g["game_id"]): g for g in capture["official_schedule"]}
    supported_games = {}
    for row in evidence.get("games", []):
        game_id = str(row["game_id"])
        if game_id in supported_games or game_id not in games_by_id:
            raise ValueError("unknown or duplicate pregame game ID")
        official = games_by_id[game_id]
        for key in ("date", "home_team", "away_team", "start_utc"):
            if row.get(key) != official[key]:
                raise ValueError(f"pregame {key} disagrees with official schedule for {game_id}")
        # The runner additionally enforces stage/cutoff and complete skater census.
        if row.get("mode") != mode or not usable(row, as_of):
            raise ValueError(f"pregame game evidence is unsourced, future-dated or wrong-stage: {game_id}")
        supported_games[game_id] = row

    annotations_by_key = {}
    raw_goals = {(str(x["gameId"]), str(x["eventId"])): x
                 for x in capture.get("historicalOfficialPbpEvents", [])}
    external = evidence.get("historical_goal_annotations", [])
    external_ids = {(str(r["gameId"]), str(r["eventId"])) for r in external}
    automatic = [r for r in capture.get("historical_goal_annotations", [])
                 if (str(r["gameId"]), str(r["eventId"])) not in external_ids]
    for row in [*automatic, *external]:
        k = str(row["gameId"]), str(row["eventId"])
        goal = raw_goals.get(k)
        if k in annotations_by_key or goal is None:
            raise ValueError(f"annotation lacks unique credited NHL event: {k}")
        if (str(row.get("shooterId")) != str(goal["shooterId"])
                or str(row.get("goalieId")) != str(goal["goalieId"])
                or row.get("date") != goal["date"]):
            raise ValueError(f"annotation disagrees with credited scorer, goalie or date: {k}")
        if not usable(row, as_of):
            raise ValueError(f"annotation unsourced or future-dated: {k}")
        annotations_by_key[k] = row
    goals = []
    for k, raw in raw_goals.items():
        goal = {**raw, "published_at": raw["observed_at"]}
        annotation = annotations_by_key.get(k)
        if annotation:
            goal.update({k2: annotation[k2] for k2 in ANNOTATIONS if k2 in annotation})
            goal["annotation_source"] = annotation["source"]
            goal["official_source"] = raw["source"]
            goal["source"] = annotation["source"]
            # Use the latest time when BOTH inputs were available to this runner.
            goal["published_at"] = max((raw["observed_at"], annotation["published_at"]), key=instant)
        goals.append(goal)
    ledger = {
        "as_of": capture["observed_at"], "mode": mode,
        "whole_slate": evidence.get("whole_slate") is True,
        "slate": {"frozen_game_ids": capture.get("frozen_game_ids", []), "game_ids": list(games_by_id), "date": slate_day,
                  "source": f"{NHL}/score/{slate_day}", "published_at": capture["observed_at"]},
        "games": [supported_games.get(k, dict(v, mode=mode, published_at=v["observed_at"],
                                             schedule_only=True))
                  for k, v in games_by_id.items()], "historicalOfficialPbpEvents": goals,
        "opportunities": evidence.get("opportunities", []), "deployments": evidence.get("deployments", []),
    }
    return ledger, evidence.get("roster", [])


def choose_projected_goalie(rows, as_of, start_utc):
    """Select only a uniquely source-supported projected/confirmed starter."""
    valid=[]
    start=instant(start_utc)
    for row in rows or []:
        data=row.get("data") or {}
        goalie_id=str(data.get("goalieId") or "")
        observed=row.get("observedAt")
        source=row.get("sourceUrl")
        status=str(data.get("status") or "").upper()
        if not goalie_id or not observed or not source:
            continue
        try:
            published=instant(observed)
        except (TypeError,ValueError):
            continue
        if published>as_of or published>=start:
            continue
        if status not in {"EXPECTED","CONFIRMED","PROJECTED","STARTER"} and data.get("projectedPreferred") is not True:
            continue
        preference = data.get("projectedPreferred")
        valid.append({"id":goalie_id,"status":status,
                      "preferred":preference is True,
                      "explicitly_not_preferred":preference is False,
                      "source":source,"published_at":observed})
    preferred={x["id"] for x in valid if x["preferred"]}
    confirmed={x["id"] for x in valid if x["status"]=="CONFIRMED"}
    all_ids={x["id"] for x in valid}
    explicitly_not_preferred={x["id"] for x in valid if x["explicitly_not_preferred"]}
    remaining=all_ids-explicitly_not_preferred
    # A unique confirmed starter outranks a projected preference. Otherwise
    # use one preferred candidate, or the sole candidate not explicitly
    # disfavored by the dated projection source. Multiple neutral candidates
    # remain unresolved; never choose by list order.
    # Conflicting explicit confirmations cannot be converted to a projected
    # preference. A later report from the same source supersedes its own prior report.
    confirmed_rows = [x for x in valid if x["status"] == "CONFIRMED"]
    latest_by_source = {}
    for x in confirmed_rows:
        latest_by_source[x["source"]] = max(latest_by_source.get(x["source"], instant(x["published_at"])), instant(x["published_at"]))
    confirmed = {x["id"] for x in confirmed_rows if instant(x["published_at"]) == latest_by_source[x["source"]]}
    if len(confirmed) > 1:
        return None, valid
    selected=(confirmed if len(confirmed)==1 else
              preferred if len(preferred)==1 else
              remaining if len(remaining)==1 else set())
    if len(selected)!=1:
        return None,valid
    chosen=next(iter(selected))
    return chosen,[x for x in valid if x["id"]==chosen]


def collect_handedness(roster, goals, slate_day, fetch=official_json, observed_at=utc_now, workers=12, saved_hands=None):
    """Join NHL Stats bios handedness to every current skater and credited goal shooter.

    The batch bios report is preferred. Missing/ambiguous IDs are resolved from
    the NHL player landing endpoint; unknown hands stay unknown.
    """
    day = date.fromisoformat(slate_day)
    season_start = day.year if day.month >= 9 else day.year - 1
    season_id = f"{season_start}{season_start + 1}"
    bios_url = (
        "https://api.nhle.com/stats/rest/en/skater/bios"
        f"?cayenneExp=seasonId={season_id}&limit=-1&start=0"
    )
    required = {
        str(row.get("player_id")) for row in roster if row.get("player_id")
    } | {
        str(goal.get("shooterId")) for goal in goals if goal.get("shooterId")
    }
    by_id = {pid: value for pid,value in (saved_hands or {}).items() if pid in required}
    cached_ids = set(by_id)
    ambiguous = set()
    batch_error = None
    try:
        payload = fetch(bios_url) if required - cached_ids else {'data': []}
        rows = payload.get("data") if isinstance(payload, dict) else None
        if not isinstance(rows, list):
            raise ValueError("NHL Stats skater bios response has no data list")
        for row in rows:
            pid = str(row.get("playerId") or "")
            hand = str(row.get("shootsCatches") or "").strip().upper()
            if pid not in required or pid in cached_ids or hand not in {"L", "R"}:
                continue
            if pid in by_id and by_id[pid][0] != hand:
                ambiguous.add(pid)
            else:
                by_id[pid] = (hand, bios_url, None)
        for pid in ambiguous:
            by_id.pop(pid, None)
        batch_at = observed_at()
        by_id = {
            pid: (hand, source, old_at or batch_at)
            for pid, (hand, source, old_at) in by_id.items()
        }
    except (OSError, ValueError, KeyError, TypeError) as error:
        batch_error = str(error)
        by_id = {pid: value for pid,value in (saved_hands or {}).items() if pid in required}

    missing = sorted(required - set(by_id))
    def landing(pid):
        url = f"{NHL}/player/{pid}/landing"
        try:
            payload = fetch(url)
            hand = str((payload or {}).get("shootsCatches") or "").strip().upper()
            if hand not in {"L", "R"}:
                raise ValueError("player landing has no L/R shootsCatches value")
            return pid, (hand, url, observed_at()), None
        except (OSError, ValueError, KeyError, TypeError) as error:
            return pid, None, str(error)

    fallback_errors = {}
    if missing:
        with ThreadPoolExecutor(max_workers=max(1, min(workers, len(missing)))) as pool:
            for pid, result, error in pool.map(landing, missing):
                if result:
                    by_id[pid] = result
                elif error:
                    fallback_errors[pid] = error

    # Preserve an already sourced L/R value only when no newer NHL profile
    # source supplied it; never invent a handedness for an unknown player.
    for row in roster:
        pid = str(row.get("player_id") or "")
        if pid in by_id:
            hand, source, stamp = by_id[pid]
            row["shoots"] = hand
            row["shoots_source"] = source
            row["shoots_published_at"] = stamp
            row["shoots_source_type"] = (
                "NHL_STATS_REST_SKATER_BIOS" if source == bios_url else "NHL_PLAYER_LANDING"
            )
        elif str(row.get("shoots") or "").strip().upper() in {"L", "R"}:
            row["shoots"] = str(row["shoots"]).strip().upper()
            row["shoots_source"] = row.get("source")
            row["shoots_published_at"] = row.get("published_at")
            row["shoots_source_type"] = "OFFICIAL_ROSTER_FIELD"
        else:
            row["shoots"] = None
            row["shoots_source"] = None
            row["shoots_published_at"] = None
            row["shoots_source_type"] = None

    for goal in goals:
        pid = str(goal.get("shooterId") or "")
        if pid in by_id:
            hand, source, stamp = by_id[pid]
            goal["shooterHandedness"] = hand
            goal["shooterHandednessSource"] = source
            goal["shooterHandednessPublishedAt"] = stamp

    latest = [v[2] for v in by_id.values() if v[2]]
    return {
        "status": "DATED_HANDEDNESS_JOINED" if by_id else "HANDEDNESS_UNAVAILABLE",
        "bios_source": bios_url,
        "bios_error": batch_error,
        "bios_matched_count": sum(1 for v in by_id.values() if v[1] == bios_url),
        "player_landing_fallback_count": sum(1 for v in by_id.values() if v[1] != bios_url),
        "matched_player_count": len(by_id),
        "required_player_count": len(required),
        "missing_player_ids": sorted(required - set(by_id)),
        "ambiguous_bios_player_ids": sorted(ambiguous),
        "fallback_errors": fallback_errors,
        "observed_at": max(latest, key=instant) if latest else observed_at(),
        "independent_source_per_player": True,
    }


def evidence_from_source_snapshot(snapshot, capture, mode):
    """Build the independent Unrestricted pool from the frozen official source snapshot.

    The Original engine's gate decisions/cards are never read. Only shared raw
    schedule, roster, goalie-identity and projected deployment evidence is reused.
    """
    slate_day=capture["date"]
    if snapshot.get("date")!=slate_day:
        raise ValueError("Original source snapshot date does not match Unrestricted slate")
    as_of=instant(capture["observed_at"])
    schedule={str(g["game_id"]):g for g in capture["official_schedule"]}
    games=[]
    roster=[]
    issues=[]
    for source_game in snapshot.get("games",[]):
        gid=str(source_game.get("id") or "")
        official=schedule.get(gid)
        if not official:
            issues.append({"game_id":gid,"reason":"source snapshot game absent from official schedule"})
            continue
        home=str(source_game.get("home") or "")
        away=str(source_game.get("away") or "")
        if (home!=official["home_team"] or away!=official["away_team"]
                or source_game.get("date")!=slate_day
                or source_game.get("startUTC")!=official["start_utc"]):
            issues.append({"game_id":gid,"reason":"source snapshot matchup/date/start disagrees with official schedule"})
            continue
        start=official["start_utc"]
        home_goalie,home_goalie_sources=choose_projected_goalie(
            source_game.get("goalies",{}).get(home,[]),as_of,start)
        away_goalie,away_goalie_sources=choose_projected_goalie(
            source_game.get("goalies",{}).get(away,[]),as_of,start)
        row={
            "game_id":gid,"date":slate_day,"home_team":home,"away_team":away,
            "start_utc":start,"game_state":source_game.get("gameState"),
            "mode":mode,"confirmed":False,
            "source":source_game.get("officialSourceUrl"),
            "published_at":source_game.get("officialObservedAt"),
            "home_goalie":home_goalie,"away_goalie":away_goalie,
            "home_goalie_sources":home_goalie_sources,
            "away_goalie_sources":away_goalie_sources,
            "home_skater_ids":[],"away_skater_ids":[],
        }
        if not row["source"] or not row["published_at"]:
            issues.append({"game_id":gid,"reason":"official game source receipt missing"})
            continue
        for team,opponent_goalie,side in (
            (home,away_goalie,"home"),(away,home_goalie,"away")
        ):
            team_roster=(source_game.get("rosters",{}).get(team) or {})
            roster_data=team_roster.get("data") or {}
            roster_source=team_roster.get("sourceUrl")
            roster_at=team_roster.get("observedAt")
            if not roster_source or not roster_at:
                issues.append({"game_id":gid,"team":team,"reason":"official roster receipt missing"})
                continue
            for player in roster_data.get("players",[]):
                if str(player.get("position") or "").upper()=="G":
                    continue
                availability=str(player.get("availability") or "UNVERIFIED").upper()
                if availability in {"INJURED","SCRATCHED","UNAVAILABLE","IR","LTIR"}:
                    continue
                player_id=str(player.get("id") or "")
                if not player_id:
                    continue
                dep=player.get("deployment") or {}
                dep_data=dep.get("data") or {}
                dep_source=dep.get("sourceUrl")
                dep_at=dep.get("observedAt")
                units=[]
                ev=dep_data.get("EV") or dep_data.get("canonicalEV")
                pp=dep_data.get("PP") or dep_data.get("canonicalPP")
                if ev and dep_source and dep_at and dep_data.get("status","PROJECTED") in {"PROJECTED","CONFIRMED"}:
                    units.append("EV:"+str(ev))
                if pp and dep_source and dep_at and dep_data.get("status","PROJECTED") in {"PROJECTED","CONFIRMED"}:
                    pp_value=str(pp)
                    units.append("PP:"+ (pp_value if pp_value.upper().startswith("PP") else "PP"+pp_value))
                player_row={
                    "game_id":gid,"team":team,"player_id":player_id,
                    "player":player.get("name"),"position":player.get("position"),
                    "availability":availability,"goalie":opponent_goalie,
                    "shoots":player.get("shootsCatches"),
                    "mode":mode,"confirmed":False,
                    "source":roster_source,"published_at":roster_at,
                    "identity_source":roster_source,
                    "projected_units":units,
                    "projected_unit":units[0] if units else None,
                    "unit_source":dep_source,"unit_published_at":dep_at,
                    "deployment_status":dep_data.get("status"),
                    "deployment_source_type":dep_data.get("sourceType"),
                }
                roster.append(player_row)
                row[f"{side}_skater_ids"].append(player_id)
        games.append(row)
    return {
        "date":slate_day,"mode":mode,"games":games,"roster":roster,
        "opportunities":[],"deployments":[],
        "source_snapshot_sha256":sha256(json.dumps(snapshot,sort_keys=True,separators=(",",":")).encode()).hexdigest(),
        "source_snapshot_game_count":len(snapshot.get("games",[])),
        "source_snapshot_issues":issues,
    }


def derive_projected_route_inputs(ledger, roster, *, include_unknown_targets=False):
    """Project historical scorer roles only onto a sourced current line unit.

    This is candidate evidence, not confirmation of tonight's finisher. A route
    exists only when an official credited goal has a dated recap annotation and
    the scorer is independently joined to a current projected unit.
    """
    slate_day=ledger["slate"]["date"]
    as_of=instant(ledger["as_of"])
    games={str(g["game_id"]):g for g in ledger["games"] if not g.get("schedule_only")}
    current={}
    for row in roster:
        gid=str(row.get("game_id") or "")
        pid=str(row.get("player_id") or "")
        units=row.get("projected_units") or ([row.get("projected_unit")] if row.get("projected_unit") else [])
        if gid and pid and units:
            current.setdefault((gid,pid),[]).append(row)
    # Strength is already documented on published Ledger goal cards. Preserve
    # it across the exact credited-goal join rather than treating a line
    # assignment alone as access to a known different-strength finish.
    ledger_strength = {}
    for event in (ledger.get("permanent_player_profiles") or {}).get("verified_goal_event_ledger", []):
        key = tuple(str(event.get(field) or "") for field in
                    ("gameId", "eventId", "shooterId", "goalieId", "date"))
        strength = event.get("strength")
        if all(key) and strength in ("EV", "PP", "PK"):
            ledger_strength.setdefault(key, set()).add(strength)
    peers = {}
    if include_unknown_targets:
        for row in roster:
            for unit in row.get("projected_units") or []:
                key = (str(row["game_id"]), str(row["team"]), unit)
                peers.setdefault(key, set()).add(str(row["player_id"]))
    opportunities=[]
    deployments=[]
    deployment_keys=set()
    opportunity_keys=set()

    def add_role(gid, team, unit, player_id, role, source, published_at, goal_ref, role_source):
        key=(gid,team,unit,str(player_id),role)
        if key in deployment_keys:
            return
        deployment_keys.add(key)
        deployments.append({
            "game_id":gid,"team":team,"unit":unit,"player_id":str(player_id),
            "role":role,"date":slate_day,"mode":"projected","confirmed":False,
            "source":source,"published_at":published_at,
            "role_projection_method":"HISTORICAL_CREDITED_GOAL_CHAIN_JOINED_TO_DATED_PROJECTED_LINE_UNIT",
            "role_evidence_source":role_source,"role_evidence_goal":goal_ref,
            "not_current_role_confirmation":True,
        })

    for goal in ledger.get("historicalOfficialPbpEvents",[]):
        # A dated pregame finish supports a mechanism, not a recency
        # ranking. Today's independently sourced unit supplies deployment.
        goal_day = goal.get("date")
        if not isinstance(goal_day, str) or not goal_day or goal_day >= slate_day:
            continue
        if (goal.get("type")!="goal" or goal.get("credited") is not True
                or goal.get("emptyNet") is True or not goal.get("goalieId")
                or not goal.get("finishingAction")):
            continue
        unknown_target = not goal.get("goalieTarget")
        if unknown_target and not include_unknown_targets:
            continue
        scorer_id=str(goal.get("shooterId") or "")
        if not scorer_id:
            continue
        annotation_source=goal.get("annotation_source") or goal.get("source")
        annotation_at=goal.get("published_at")
        if not annotation_source or not annotation_at:
            continue
        goal_ref={"gameId":str(goal.get("gameId")),"eventId":str(goal.get("eventId")),
                  "date":goal.get("date"),"scorerId":scorer_id}
        strength_key = tuple(str(goal.get(field) or "") for field in
                             ("gameId", "eventId", "shooterId", "goalieId", "date"))
        strengths = set(ledger_strength.get(strength_key, ()))
        if goal.get("strength") in ("EV", "PP", "PK"):
            strengths.add(goal["strength"])
        if len(strengths) > 1:
            continue
        documented_strength = next(iter(strengths), None)
        for (gid,pid),scorer_rows in current.items():
            if pid!=scorer_id or gid not in games:
                continue
            game=games[gid]
            start=instant(game["start_utc"])
            for scorer in scorer_rows:
                team=str(scorer["team"])
                units=scorer.get("projected_units") or ([scorer.get("projected_unit")] if scorer.get("projected_unit") else [])
                for unit in units:
                    unit=str(unit)
                    unit_strength = unit.split(":", 1)[0] if ":" in unit else None
                    if documented_strength and unit_strength in ("EV", "PP", "PK") and unit_strength != documented_strength:
                        continue
                    if unknown_target:
                        # Evaluate the event on its own unit even when another
                        # goal already established a role for this player.
                        if not documented_strength:
                            continue
                        if unit_strength != documented_strength:
                            continue
                        # Historical setup presence is G7 evidence, not a G5 veto.
                        # Unknown net target is carried with a flag; use the exact
                        # credited event and verified current unit at its strength.
                    unit_source=(
                        (scorer.get("unit_source_by_unit") or {}).get(unit)
                        or scorer.get("unit_source") or scorer.get("source")
                    )
                    unit_at=(
                        (scorer.get("unit_published_at_by_unit") or {}).get(unit)
                        or scorer.get("unit_published_at") or scorer.get("published_at")
                    )
                    if not unit_source or not unit_at:
                        continue
                    published=max(instant(annotation_at),instant(unit_at))
                    if published>as_of or (not ledger.get("whole_slate") and published>=start):
                        continue
                    add_role(gid,team,unit,pid,"finisher",unit_source,unit_at,goal_ref,annotation_source)
                    key=(gid,team,pid,goal_ref["gameId"],goal_ref["eventId"],unit)
                    if key in opportunity_keys:
                        continue
                    opportunity_keys.add(key)
                    opportunities.append({
                        "game_id":gid,"team":team,"unit":unit,
                        "start_utc":game["start_utc"],"date":slate_day,
                        "mode":"projected","confirmed":False,
                        "finishing_role":"finisher","action":goal["finishingAction"],
                        "goalie_target":goal.get("goalieTarget"),
                        **({"historical_target_missing": True} if unknown_target else {}),
                        "shooting_orientation":None,
                        "creation":goal.get("delivery"),
                        "opportunity_origin":goal.get("opportunityOrigin"),
                        "defensive_breakdown":goal.get("defensiveBreakdown"),
                        "source":annotation_source,"published_at":published.isoformat(),
                        "deployment_source":unit_source,
                        "historical_goal_reference":goal_ref,
                        "historical_goalie_id":str(goal.get("goalieId") or ""),
                        "unit_kind":unit_strength,
                        "historical_strength":documented_strength,
                        "role_projection_method":"HISTORICAL_CREDITED_GOAL_CHAIN_JOINED_TO_DATED_PROJECTED_LINE_UNIT",
                        "not_current_role_confirmation":True,
                    })
    return opportunities,deployments


def restore_ledger_units(ledger, roster):
    """Supplement the live roster only with dated, same-game projected assignments."""
    players = {(str(p["game_id"]), p["team"], str(p["player_id"])): p for p in roster}
    cutoff = instant(ledger["as_of"])
    game_starts = {str(g["game_id"]): g.get("start_utc") for g in ledger.get("games", [])}
    for row in ledger.get("deployments", []):
        key = (str(row.get("game_id")), row.get("team"), str(row.get("player_id")))
        player = players.get(key)
        unit = row.get("unit")
        if (not player or row.get("date") != ledger["slate"]["date"]
                or row.get("mode") != "projected" or not row.get("source")
                or not isinstance(unit, str) or not unit.startswith(("EV:", "PP:"))
                or not unit.split(":", 1)[1]):
            continue
        try:
            observed = instant(row.get("published_at"))
            if observed > cutoff or observed >= instant(game_starts.get(key[0])):
                continue
        except (TypeError, ValueError):
            continue
        known = list(player.get("projected_units") or
                     ([player["projected_unit"]] if player.get("projected_unit") else []))
        if unit in known:
            continue
        family = unit.split(":", 1)[0]
        if any(u.split(":", 1)[0] == family for u in known):
            continue  # Existing dated assignment controls; no invented second line.
        player["projected_units"] = known + [unit]
        player.setdefault("unit_source_by_unit", {})[unit] = row["source"]
        player.setdefault("unit_published_at_by_unit", {})[unit] = row["published_at"]


def restore_current_lineup_observations(document, ledger, roster):
    """Fill only missing current units from an exact dated Ledger lineup receipt."""
    from unrestricted.nhl_projected_lineups import ROTOWIRE, ROTOWIRE_ADV, ROTOWIRE_TOMORROW
    cutoff = instant(ledger["as_of"])
    games = {str(g["game_id"]):g for g in ledger["games"]}
    allowed = {ROTOWIRE, ROTOWIRE_ADV, ROTOWIRE_TOMORROW}
    units_allowed = {*[f"EV:F{i}" for i in range(1,5)], *[f"EV:D{i}" for i in range(1,4)],
                     "PP:PP1", "PP:PP2", "PK:PK1", "PK:PK2"}
    receipts = []
    for p in roster:
        gid,pid = str(p["game_id"]),str(p["player_id"])
        game = games.get(gid)
        if not game or game.get("schedule_only"): continue
        start=instant(game["start_utc"])
        known=list(p.get("projected_units") or ([p["projected_unit"]] if p.get("projected_unit") else []))
        known_kinds={u.split(":",1)[0] for u in known}
        candidates={}
        for o in (document.get("skaters",{}).get(pid,{}) or {}).get("lineup_observations",[]):
            if str(o.get("game_id"))!=gid or str(o.get("player_id"))!=pid or o.get("team")!=p["team"] or o.get("mode")!="projected" or o.get("source") not in allowed: continue
            try:
                obs_at=instant(o["published_at"])
                if obs_at>cutoff or obs_at>=start: continue
            except (KeyError,TypeError,ValueError): continue
            units=o.get("projected_units") or ([o["projected_unit"]] if o.get("projected_unit") else [])
            for unit in units:
                if unit not in units_allowed: continue
                kind=unit.split(":",1)[0]
                if kind in known_kinds: continue
                src=(o.get("unit_source_by_unit") or {}).get(unit) or (o.get("unit_source") if len(units)==1 else None)
                stamp=(o.get("unit_published_at_by_unit") or {}).get(unit) or (o.get("unit_published_at") if len(units)==1 else None)
                try:
                    stamp_at=instant(stamp)
                    if src not in allowed or stamp_at>obs_at or stamp_at>cutoff or stamp_at>=start: continue
                except (TypeError,ValueError): continue
                candidates.setdefault(kind,[]).append((obs_at,stamp_at,unit,src,stamp))
        added=False
        for kind,rows in candidates.items():
            latest=max(r[0] for r in rows)
            recent=[r for r in rows if r[0]==latest]
            if len({r[2] for r in recent})!=1: continue
            _,_,unit,source,stamp=max(recent,key=lambda r:r[1])
            known.append(unit)
            p["unit_source_by_unit"]={**(p.get("unit_source_by_unit") or {}),unit:source}
            p["unit_published_at_by_unit"]={**(p.get("unit_published_at_by_unit") or {}),unit:stamp}
            receipts.append(dict(game_id=gid,player_id=pid,team=p["team"],unit=unit,source=source,published_at=stamp))
            added=True
        if added:
            p["projected_units"]=known
            p["projected_unit"]=known[0]
            p["unit_source"]=(p.get("unit_source_by_unit") or {}).get(known[0],p.get("unit_source"))
            p["unit_published_at"]=(p.get("unit_published_at_by_unit") or {}).get(known[0],p.get("unit_published_at"))
    return receipts


def lineup_source_receipts(games, roster):
    """Audit exact supplied goalie and unit evidence; never add or remove a skater."""
    expected = {**{f"EV:F{i}": 3 for i in range(1,5)},
                **{f"EV:D{i}": 2 for i in range(1,4)},
                "PP:PP1": 5, "PP:PP2": 5}
    rows = []
    for g in games:
        gid = str(g["game_id"])
        record = {k:g.get(k) for k in ("game_id","start_utc","source","published_at","home_team","away_team","home_goalie","away_goalie","home_goalie_status","away_goalie_status","home_goalie_sources","away_goalie_sources","secondary_lineup_receipts","official_playing_roster_receipt","goalie_confirmation_receipts")}
        record["teams"] = {}
        for side in ("home", "away"):
            team = g.get(side+"_team")
            if not team: continue
            ps = [p for p in roster if str(p.get("game_id")) == gid and p.get("team") == team]
            units = {u:[] for u in expected}
            for p in ps:
                for unit in (p.get("projected_units") or ([p["projected_unit"]] if p.get("projected_unit") else [])):
                    units.setdefault(unit,[]).append({
                        "player_id":str(p["player_id"]),
                        "source":p.get("unit_source_by_unit",{}).get(unit) or p.get("unit_source"),
                        "published_at":p.get("unit_published_at_by_unit",{}).get(unit) or p.get("unit_published_at"),
                        **({"secondary_receipt":p["unit_secondary_receipts"][unit]} if unit in p.get("unit_secondary_receipts",{}) else {})})
            counts = {u:len({m["player_id"] for m in units[u]}) for u in expected}
            record["teams"][team] = {"units":units,"unit_counts":counts,
                "incomplete_units":[u for u,n in expected.items() if counts[u]!=n],
                "skaters_without_units":[str(p["player_id"]) for p in ps if not (p.get("projected_units") or p.get("projected_unit"))]}
        rows.append(record)
    return rows


def projected_routes_with_handoff(ledger, roster):
    """Keep distinct goal/unit receipts. G4 supplies the opposing target."""
    return derive_projected_route_inputs(ledger, roster, include_unknown_targets=True)


def attach_reviewed_scorer_evidence(permanent, saved, as_of):
    """Enrich only verified credited events. Keep the published Ledger intact."""
    path = Path(__file__).resolve().parents[1] / "data" / "reviewed-scorer-archetypes.json"
    bundle = json.loads(path.read_text(encoding="utf-8"))
    stamp = bundle["observed_at"]
    if instant(stamp) > instant(as_of):
        return

    def key(row):
        return tuple(str(row.get(field) or "") for field in
                     ("gameId", "eventId", "shooterId", "goalieId"))

    verified = {}
    for event in permanent.get("verified_goal_event_ledger", []):
        if event.get("source") and event.get("published_at") and instant(event["published_at"]) <= instant(as_of):
            verified.setdefault(key(event), []).append(event)
    for receipt in bundle["annotations"]:
        identity = key(receipt)
        if not all(identity) or identity not in verified or not receipt.get("source"):
            continue
        profile = saved.get("skaters", {}).get(identity[2])
        if profile is None:
            continue
        goals = profile.get("goals") or []
        matches = [goal for goal in goals if key(goal) == identity]
        records = verified[identity] + matches
        if any((r.get("shooterArchetype") and
                r["shooterArchetype"] != receipt["shooterArchetype"]) or any(
                f.get("field") == "shooterArchetype" and not f.get("resolved")
                for f in (r.get("field_conflicts") or []) + (r.get("field_reviews") or []))
               for r in records):
            continue
        if not matches:
            matches = [dict(verified[identity][0])]
            goals.extend(matches)
        for goal in matches:
            if goal.get("shooterArchetype") and goal.get("shooterArchetypeSource"):
                continue
            goal.update(shooterArchetype=receipt["shooterArchetype"],
                        shooterArchetypeSource=receipt["source"],
                        archetypeBasis=receipt["basis"], archetypeReviewedAt=stamp)
        profile["goals"] = goals


def published_player_card_inputs(document, as_of, slate_day):
    """Translate the published complete Ledger into the existing gate input schema.

    This is a source adapter only: retain documented receipts, never infer a
    gate decision or a missing field. The separate dated seed is not a live input.
    """
    try:
        from .ledger_handoff import (
            published_card_archetype_evidence, available_review_fields,
        )
    except ImportError:
        from ledger_handoff import published_card_archetype_evidence, available_review_fields
    stamp = document["as_of"]
    season = (document.get("official_season_coverage") or {}).get("season")
    if instant(stamp) > instant(as_of) or document["date"] > slate_day:
        raise ValueError("Published player Ledger is dated after the requested input window")
    permanent = {
        "version": "published-complete-player-ledger",
        "as_of": stamp, "coverage": document.get("coverage", {}),
        "official_season": season,
        "goalies": {}, "skaters": {},
        "verified_goal_event_ledger": [], "scorer_archetype_annotations": [],
    }
    saved = {"schema_version": 1, "as_of": stamp, "date": document["date"],
             "goalies": {}, "skaters": {}}
    all_events = {}
    all_annotations = {}
    for group, event_field in (("goalies", "concessions"), ("skaters", "goals")):
        for pid, card in document[group].items():
            pid = str(pid)
            profile = dict(card.get("permanent") or {})
            profile.update({key: card[key] for key in ("player_id", "name", "position")
                            if card.get(key) is not None})
            # Read the same documented archetype category displayed on each
            # public Ledger card. The helper validates the exact official goal,
            # annotation identity, season, source receipt and open field reviews.
            card_evidence = published_card_archetype_evidence(card, group, season, as_of)
            card_labels = sorted({row["shooterArchetype"] for row in card_evidence})
            if group == "skaters":
                profile["documented_archetype_labels"] = sorted({
                    *(profile.get("documented_archetype_labels") or []), *card_labels
                })
                profile["scorer_archetype_annotations"] = list(card.get("scorer_archetype_annotations") or [])
            else:
                # The goalie card's "Documented scorer archetypes conceded to"
                # category is a first-class Master Ledger weakness. Preserve
                # both its labels and the official-event source receipts for
                # G0/G2; do not throw away the category after calculating it.
                profile["documented_concession_archetype_labels"] = card_labels
                profile["documented_concession_archetype_evidence"] = card_evidence
                profile["scorer_annotations_against"] = list(card.get("scorer_annotations_against") or [])
            scout = dict(card.get("scouting") or {})
            scout["name"] = card.get("name")
            scout["position"] = card.get("position")
            rows = {}
            for row in [*(scout.get(event_field) or []), *(card.get("joined_goal_events") or [])]:
                event = dict(available_review_fields(row, as_of))
                if not event.get("published_at"):
                    # A dated, published Ledger is itself an observation receipt.
                    # Preserve the original source; use publication as the latest
                    # known availability time, never the historical game date.
                    event["published_at"] = event.get("observed_at") or stamp
                    event["ledger_publication_receipt"] = stamp
                if not event.get("source") or not event.get("published_at"):
                    continue
                if instant(event["published_at"]) > instant(as_of):
                    continue
                key = tuple(str(event.get(k) or "") for k in
                            ("gameId", "eventId", "shooterId", "goalieId"))
                if not all(key[:3]):
                    continue
                encoded = json.dumps(event, sort_keys=True, separators=(",", ":"))
                rows[encoded] = event
                if all(key):
                    all_events[encoded] = event
            scout[event_field] = list(rows.values())
            annotation_rows = (
                card.get("scorer_archetype_annotations") if group == "skaters"
                else card.get("scorer_annotations_against")
            ) or []
            for row in annotation_rows:
                if row.get("source") and row.get("published_at") and instant(row["published_at"]) <= instant(as_of):
                    all_annotations[json.dumps(row, sort_keys=True)] = row
            if group == "skaters":
                hand = card.get("official_handedness") or {}
                if hand.get("hand") in ("L", "R") and hand.get("source"):
                    receipt = {"hand": hand["hand"], "source": hand["source"], "published_at": stamp}
                    hands = list(scout.get("hands") or [])
                    if receipt not in hands:
                        hands.append(receipt)
                    scout["hands"] = hands
                else:
                    scout.setdefault("hands", [])
            permanent[group][pid] = profile
            saved[group][pid] = scout
    from nhl_true_blender_engine.player_ledger_supersessions import load_corrections, apply_permanent_corrections
    apply_permanent_corrections(permanent, load_corrections(as_of=as_of))
    permanent["verified_goal_event_ledger"] = list(all_events.values())
    permanent["scorer_archetype_annotations"] = list(all_annotations.values())
    return permanent, saved


def execute(capture, evidence, mode, input_snapshot_dir=None, *, goal_scorer_dna_output=None, apply_goal_scorer_dna=False):
    # Use the permanent ledger for G0–G3; gather supplemental events for G4–G9.
    from unrestricted.g2_player_research import collect_player_goals
    from unrestricted.nhl_recap_evidence import collect_annotations
    from unrestricted.permanent_gate_evidence import collect_goalie_edge, target_lane
    from unrestricted.ledger_handoff import saved_goalie_zones
    from zoneinfo import ZoneInfo
    import os
    scouting_path = Path(os.environ.get("BLENDER_EVIDENCE_CACHE", ".blender-evidence-cache")) / "g2-scouting-ledger.json"
    live_capture = capture["date"] >= datetime.now(ZoneInfo("America/New_York")).date().isoformat()
    document = {}
    if live_capture:
        url = "https://benhavinsports.github.io/Goals/data/player-ledger.json"
        with open_public(Request(url, headers={"Accept": "application/json"}), timeout=60) as stream:
            raw = stream.read()
        document = json.loads(raw)
        capture["observed_at"] = utc_now()
        permanent_profiles, saved = published_player_card_inputs(
            document, capture["observed_at"], capture["date"])
        permanent_profiles["published_source"] = url
        permanent_profiles["published_sha256"] = sha256(raw).hexdigest()
    else:
        # Historical replays use their supplied immutable snapshots, not a live Ledger.
        permanent_profiles = evidence.get("permanent_player_profiles") or {}
        saved = evidence.get("scouting_ledger") or {}
    saved_hands = {}
    for pid, profile in saved.get("skaters",{}).items():
        hands = [h for h in profile.get("hands",[]) if h.get("hand") in ("L","R") and h.get("source") and h.get("published_at") and instant(h["published_at"]) <= instant(capture["observed_at"])]
        if hands and len({h["hand"] for h in hands}) == 1:
            h = max(hands, key=lambda h: instant(h["published_at"]))
            saved_hands[pid] = (h["hand"],h["source"],h["published_at"])
    # Current EDGE data must never be imported into a historical replay.
    edge_profiles, edge_errors = ({}, [])
    if live_capture:
        edge_profiles = {pid:p["edge"] for pid,p in saved.get("goalies",{}).items() if p.get("edge",{}).get("areas")}
        missing_games = [{**g, **{k: None for k in ("home_goalie","away_goalie") if str(g.get(k)) in edge_profiles}} for g in evidence.get("games",[])]
        fresh, edge_errors = collect_goalie_edge(missing_games, capture["date"], official_json, utc_now)
        edge_profiles.update(fresh)
        capture["observed_at"] = utc_now()
    else:
        edge_profiles = evidence.get("goalie_edge_profiles", {})
    # The same G0 cutoff and Ledger-first profile lookup are used by the collector and solver.
    g0_evidence_as_of = capture["observed_at"]
    g0_zones = saved_goalie_zones(permanent_profiles, instant(capture["observed_at"]), saved)

    attacking_roster = []
    target_lanes = {}
    dna_context = None
    if apply_goal_scorer_dna:
        from unrestricted.ledger_dna_context import LedgerDNAContext, published_ready
        if published_ready(permanent_profiles):
            from unrestricted.run_g0_g10 import merge_current_goalie_edge_profiles
            g0_zones = merge_current_goalie_edge_profiles(
                g0_zones, {k: v for k, v in edge_profiles.items() if k not in g0_zones},
                instant(capture["observed_at"]),
            )
            dna_context = LedgerDNAContext(
                permanent_profiles, {str(g["game_id"]) for g in evidence.get("games", [])},
                instant(capture["observed_at"]), capture["date"],
            )
    for game in evidence.get("games", []):
        if dna_context:
            target, _, _ = dna_context.g0(game, g0_zones)
        else:
            target, _ = target_lane(game, g0_zones)
        if target:
            target_lanes[str(game["game_id"])] = target["lane"]
            attacking_roster.extend(p for p in evidence.get("roster", [])
                if str(p.get("game_id")) == str(game["game_id"]) and p.get("team") == game.get(target["side"] + "_team"))
    # Acquire evidence independently of the eventual attack-direction verdict.
    # A goalie update must not make a previously credited current-season goal
    # appear/disappear merely because its scorer belongs to the other team.
    # G1 and subsequent eligibility remain restricted to the selected side.
    research_roster = evidence.get("roster", []) if dna_context else attacking_roster
    new_goals, extra_games, g2_coverage = collect_player_goals(
        research_roster, capture["historicalOfficialPbpEvents"], capture["date"]
    )
    g2_coverage["acquisition_scope"] = ("full_slate_roster_current_season"
                                        if dna_context else "selected_attack_side")
    capture["historicalOfficialPbpEvents"].extend(new_goals)
    if extra_games:
        annotations, errors = collect_annotations(extra_games, new_goals)
        capture["historical_goal_annotations"].extend(annotations)
        capture.setdefault("recap_errors", []).extend(errors)
    capture["observed_at"] = utc_now()
    from unrestricted.g2_expanded_research import expand
    g2_coverage["expanded_research"] = expand(capture, research_roster, target_lanes, reuse_path=scouting_path,
                                                    allow_prior_season=not bool(dna_context))
    from unrestricted.g2_moneypuck import collect_and_join
    g2_coverage["moneypuck_goal_events"] = collect_and_join(capture, research_roster, utc_now)
    capture["observed_at"] = utc_now()
    ledger, roster = build_ledger(capture, evidence, mode)
    restored_lineup_receipts = []
    if live_capture and mode == "projected":
        if __package__:
            from .secondary_lineups import merge_after_primary_ledger
        else:
            from secondary_lineups import merge_after_primary_ledger
        restored_lineup_receipts = merge_after_primary_ledger(
            ledger, roster, lambda: restore_current_lineup_observations(document, ledger, roster))
    if dna_context:
        ledger["g0_evidence_as_of"] = g0_evidence_as_of
    ledger["permanent_player_profiles"] = permanent_profiles
    ledger["scouting_ledger"] = saved
    ledger["g2_research_coverage"] = g2_coverage
    from unrestricted.g2_edge_research import collect as collect_skater_edge, merge_scouting_events
    ledger["g2_scouting_join"] = merge_scouting_events(ledger, roster)
    cached_edge = {pid:p["edge"] for pid,p in saved.get("skaters",{}).items()
                   if p.get("edge",{}).get("areas") or
                   p.get("edge",{}).get("status") == "NO_CURRENT_SEASON_TRACKING_DATA"}
    needed = [p for p in research_roster if str(p["player_id"]) not in cached_edge]
    fresh_edge, ledger["skater_edge_coverage"] = collect_skater_edge(needed, capture["date"])
    # Persist an explicit no-current-season-tracking status after the official
    # NHL game-log check, so the same absent profile is not fetched repeatedly.
    roster_by_id = {str(p.get("player_id")): p for p in research_roster}
    for pid, profile in fresh_edge.items():
        if profile.get("status") == "NO_CURRENT_SEASON_TRACKING_DATA":
            saved.setdefault("skaters", {}).setdefault(pid, {
                "player_id": pid,
                "name": roster_by_id.get(pid, {}).get("player"),
            })["edge"] = profile
    ledger["skater_edge_profiles"] = {**cached_edge, **fresh_edge}
    ledger["skater_edge_coverage"]["reused"] = len({str(p["player_id"]) for p in research_roster} & set(cached_edge))
    ledger["g2_research_coverage"]["skater_edge"] = ledger["skater_edge_coverage"]
    # Attach independently sourced aggregate profiles by stable NHL identity.
    # These are context receipts only, not gate weights or substitute routes.
    master_path = Path("data/master-ledger.json")
    if master_path.exists():
        from nhl_true_blender_engine.master_ledger import load as load_master
        try:
            master = load_master(master_path, capture["date"])
            if instant(master["observed_at"]) <= instant(ledger["as_of"]):
                ids = {str(p["player_id"]) for p in roster if p.get("player_id")}
                goalies = {str(g.get(k)) for g in ledger["games"] for k in ("home_goalie","away_goalie")}
                ledger["master_profiles"] = {
                    "source": master["source"], "observed_at": master["observed_at"],
                    "scope": master["scope"],
                    "goalies": {pid:p for pid,p in master["goalies"]["players"].items() if pid in goalies},
                    "skaters": {pid:p for pid,p in master["skaters"]["players"].items() if pid in ids},
                }
        except (OSError, ValueError, KeyError, TypeError):
            pass
    ledger["goalie_edge_profiles"] = edge_profiles
    ledger["goalie_edge_errors"] = edge_errors
    handedness_coverage = collect_handedness(
        roster, ledger["historicalOfficialPbpEvents"], capture["date"], saved_hands=saved_hands
    )
    if handedness_coverage.get("observed_at"):
        capture["observed_at"] = max(capture["observed_at"], handedness_coverage["observed_at"], key=instant)
        ledger["as_of"] = capture["observed_at"]
    # Refresh after scouting merges, before serialization. The verified event
    # can already have the reviewed style while its scouting copy lacks it.
    attach_reviewed_scorer_evidence(permanent_profiles, saved, ledger["as_of"])
    from nhl_true_blender_engine.scouting_ledger import save as save_scouting
    scouting_coverage = save_scouting(ledger, roster, scouting_path)
    if input_snapshot_dir is not None:
        save_scouting(ledger, roster, input_snapshot_dir / "scouting-ledger.json")
    derived_opportunities, derived_deployments = ([], [])
    if mode == "projected":
        # G5 must receive the same validated, exact-ID Ledger evidence as G4.
        # Keep the raw snapshot unchanged; only the projection input is enriched.
        from unrestricted.run_g0_g10 import valid_goals
        from unrestricted.ledger_handoff import (
            connect_goal_events, ledgers_by_id, enrich_official_goal_events,
            enrich_goal_creation_evidence,
        )
        cutoff = instant(ledger["as_of"])
        projection_events, _ = valid_goals(ledger, cutoff, capture["date"])
        projection_events = connect_goal_events(
            projection_events, ledgers_by_id(permanent_profiles, saved, cutoff))
        projection_events, _ = enrich_official_goal_events(projection_events, cutoff)
        projection_events, _ = enrich_goal_creation_evidence(projection_events, cutoff)
        restore_ledger_units(ledger, roster)
        projection_ledger = dict(ledger, historicalOfficialPbpEvents=projection_events)
        derived_opportunities, derived_deployments = projected_routes_with_handoff(
            projection_ledger, roster)
        ledger["opportunities"].extend(derived_opportunities)
        ledger["deployments"].extend(derived_deployments)
    runner = Path(__file__).with_name("run_g0_g10.py")
    version_receipt = verify_runner(runner)
    with TemporaryDirectory(prefix="blender-inputs-") as tmp:
        path = Path(tmp)
        ledger_path, roster_path = path / "ledger.json", path / "roster.json"
        ledger_path.write_text(json.dumps(ledger), encoding="utf-8")
        roster_path.write_text(json.dumps(roster), encoding="utf-8")
        if input_snapshot_dir is not None:
            input_snapshot_dir.mkdir(parents=True, exist_ok=True)
            (input_snapshot_dir / "ledger.json").write_bytes(ledger_path.read_bytes())
            (input_snapshot_dir / "roster.json").write_bytes(roster_path.read_bytes())
        try:
            completed = subprocess.run(
                [sys.executable, str(runner), str(ledger_path), str(roster_path), capture["date"],
                 *(["--apply-goal-scorer-dna"] if apply_goal_scorer_dna else [])],
                capture_output=True, text=True, check=True,
            )
        except subprocess.CalledProcessError as exc:
            detail = (exc.stderr or exc.stdout or "").strip()
            raise RuntimeError(
                f"Unrestricted G0-G10 subprocess failed with exit {exc.returncode}:\\n{detail}"
            ) from exc
        result = json.loads(completed.stdout)
    canonical = json.dumps([ledger, roster], sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    fingerprint = sha256(canonical.encode("utf-8")).hexdigest()
    verify_result(result, capture["date"], mode, version_receipt)
    result["run_id"] = f'{capture["date"]}.{mode}.{fingerprint[:24]}'
    if apply_goal_scorer_dna:
        dna_receipt = result.get("goal_scorer_dna_receipt") or {}
        if (dna_receipt.get("mode") != "official_g0_g10" or not dna_receipt.get("evaluated")
                or dna_receipt.get("input_sha256") != fingerprint):
            raise RuntimeError("Requested official DNA run did not verify and evaluate its Master Ledger snapshot")
        result["run_id"] += ".dna-g0-g10"
    result["input_sha256"] = fingerprint
    result["official_input_capture"] = {
        "observed_at": capture["observed_at"],
        "source_snapshot_sha256": evidence.get("source_snapshot_sha256"),
        "source_snapshot_game_count": evidence.get("source_snapshot_game_count"),
        "source_snapshot_issues": evidence.get("source_snapshot_issues", []),
        "projected_lineup_source": capture.get("projected_lineup_source"),
        "scheduled_game_ids": capture["scheduled_game_ids"],
        "frozen_game_ids": capture.get("frozen_game_ids", []),
        "credited_goal_count": len(capture["historicalOfficialPbpEvents"]),
        "handedness_coverage": handedness_coverage,
        "scouting_ledger_coverage": scouting_coverage,
        "permanent_player_ledger_coverage": {
            "version": permanent_profiles.get("version"),
            "published_source": permanent_profiles.get("published_source"),
            "published_sha256": permanent_profiles.get("published_sha256"),
            "as_of": permanent_profiles.get("as_of"),
            "goalies": len(permanent_profiles.get("goalies", {})),
            "skaters": len(permanent_profiles.get("skaters", {})),
            "goalies_with_saved_edge_zone_profiles": permanent_profiles.get("coverage", {}).get("goalies_with_saved_edge_zone_profiles", 0),
            "goalies_with_hand_position_event_evidence": permanent_profiles.get("coverage", {}).get("goalies_with_hand_position_event_evidence", 0),
            "skaters_with_direct_handedness_evidence": permanent_profiles.get("coverage", {}).get("skaters_with_direct_handedness_evidence", 0),
        },
        "g2_research_coverage": g2_coverage,
        "master_ledger_coverage": {k:len(ledger.get("master_profiles",{}).get(k,{})) for k in ("goalies","skaters")},
        "annotated_goal_count": sum(1 for g in ledger["historicalOfficialPbpEvents"] if g.get("annotation_source")),
        "recap_errors": capture.get("recap_errors", []),
        "projected_lineup_errors": capture.get("projected_lineup_errors", []),
        "lineup_source_receipts": lineup_source_receipts(ledger["games"], roster),
        "restored_ledger_lineup_receipts": restored_lineup_receipts,
        "sourced_game_lineups": sum(not g.get("schedule_only") for g in ledger["games"]),
        "collection_errors": capture["collection_errors"],
        "source_limitations": capture["missing_from_source"],
        "lookback_days": capture.get("lookback_days"),
        "eligible_projected_skater_rows": len(roster),
        "players_with_projected_unit": sum(1 for p in roster if p.get("projected_units") or p.get("projected_unit")),
        "players_with_ev_unit": sum(1 for p in roster if any(str(u).startswith("EV:") for u in p.get("projected_units",[]))),
        "players_with_pp_unit": sum(1 for p in roster if any(str(u).startswith("PP:") for u in p.get("projected_units",[]))),
        "opportunity_records": len(ledger["opportunities"]),
        "derived_opportunity_records": len(derived_opportunities),
        "deployment_role_records": len(ledger["deployments"]),
        "derived_deployment_role_records": len(derived_deployments),
        "route_input_status": (
            "SOURCE_BACKED_PROJECTED_ROUTES_AVAILABLE" if ledger["opportunities"] and ledger["deployments"]
            else "NO_SOURCE_BACKED_CURRENT_FINISHING_ROUTE_INPUTS"
        ),
    }
    if goal_scorer_dna_output is not None:
        from unrestricted.goal_scorer_dna import evaluate, write
        write(evaluate(ledger, roster, result), goal_scorer_dna_output)
    return result


def off_day(capture, day, version):
    """Only an empty official schedule before any filtering counts as an off day."""
    if (capture.get("date") != day or capture.get("official_schedule") != []
            or capture.get("scheduled_game_ids") != []):
        return None
    source = {"date": day, "scheduled_game_ids": [], "observed_at": capture["observed_at"],
              "source": f"{NHL}/score/{day}"}
    digest = sha256(json.dumps(source, sort_keys=True).encode()).hexdigest()
    return dict(date=day, slate_date=day, as_of=capture["observed_at"],
                engine="unrestricted-g0-g10", stage="NO GAMES SCHEDULED",
                selection_status="no_games_scheduled", certified=False, pregame=False,
                execution_version_receipt=version, official_input_capture=source,
                run_id=f"{day}.off-day.{digest[:24]}", input_sha256=digest,
                core=[], evaluated=[], games=[], gate_trace={})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("slate_date")
    parser.add_argument("--mode", type=str.lower, choices=["projected", "confirmed"], default="projected")
    parser.add_argument("--lookback", type=int, default=60)
    parser.add_argument("--evidence", type=Path)
    parser.add_argument("--source-snapshot", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--input-snapshot-dir", type=Path)
    parser.add_argument("--game-id", help="Optionally isolate one official scheduled game ID for a standalone G0-G10 run")
    parser.add_argument("--goal-scorer-dna-output", type=Path,
                        help="Write an independent, non-publishing DNA result beside the native run")
    parser.add_argument("--apply-goal-scorer-dna", action="store_true",
                        help="Use Gate 9 DNA evidence in the official selection, without bypassing earlier gates")
    args = parser.parse_args()
    if args.apply_goal_scorer_dna and args.goal_scorer_dna_output:
        parser.error("run the unchanged baseline separately for a shadow comparison")
    if args.goal_scorer_dna_output and (args.goal_scorer_dna_output.exists() or
            (args.output and args.goal_scorer_dna_output.resolve() == args.output.resolve())):
        parser.error("DNA needs a fresh output path separate from the native result")
    assert_live_date(args.slate_date)
    version = verify_runner(Path(__file__).with_name("run_g0_g10.py"))
    capture = collect(args.slate_date, args.lookback, recaps=True)
    if args.game_id:
        selected = [g for g in capture["official_schedule"] if str(g["game_id"]) == str(args.game_id)]
        if len(selected) != 1:
            raise ValueError(f"requested game ID {args.game_id} is not uniquely present on the official {args.slate_date} schedule")
        capture["official_schedule"] = selected
        capture["scheduled_game_ids"] = [str(selected[0]["game_id"])]
    result = off_day(capture, args.slate_date, version)
    if result is None:
        evidence = json.loads(args.evidence.read_text(encoding="utf-8")) if args.evidence else {}
        if args.mode == "projected" and args.source_snapshot:
            snapshot=json.loads(args.source_snapshot.read_text(encoding="utf-8"))
            evidence=evidence_from_source_snapshot(snapshot,capture,args.mode)
            capture["projected_lineup_errors"]=evidence.get("source_snapshot_issues",[])
            capture["projected_lineup_source"]="ORIGINAL_FROZEN_OFFICIAL_SOURCE_SNAPSHOT"
            capture["observed_at"]=utc_now()
        elif args.mode == "projected" and not args.evidence:
            if __package__:
                from .secondary_lineups import fetch_secondary
            else:
                from secondary_lineups import fetch_secondary
            from unrestricted.official_playing_roster import fetch_playing_roster
            games, roster, issues = projected_games(capture, whole_slate=False, fetch_supplement=fetch_secondary, fetch_dressed=fetch_playing_roster)
            observed = utc_now()
            capture, games, roster = restrict_to_future_games(capture, games, roster, observed)
            capture["projected_lineup_errors"] = issues
            evidence = {"date":args.slate_date,"mode":args.mode,"games":games,"roster":roster,"whole_slate":False}
        result = execute(capture, evidence, args.mode, args.input_snapshot_dir,
                         goal_scorer_dna_output=args.goal_scorer_dna_output,
                         apply_goal_scorer_dna=args.apply_goal_scorer_dna)
    encoded = json.dumps(result, indent=2) + "\n"
    if args.output:
        with args.output.open("x", encoding="utf-8") as f:
            f.write(encoded)
    else:
        sys.stdout.write(encoded)


if __name__ == "__main__":
    main()
