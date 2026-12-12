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
from tempfile import TemporaryDirectory
from concurrent.futures import ThreadPoolExecutor

if __package__:
    from .nhl_official_inputs import NHL, collect, utc_now, official_json
    from .nhl_projected_lineups import projected_games
else:
    from nhl_official_inputs import NHL, collect, utc_now, official_json
    from nhl_projected_lineups import projected_games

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
        "slate": {"game_ids": list(games_by_id), "date": slate_day,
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
    position_required = {
        str(row.get("player_id")) for row in roster
        if row.get("player_id") and not row.get("position")
    }
    position_by_id = {}
    ambiguous = set()
    batch_error = None
    valid_positions = {"C", "L", "R", "LW", "RW", "D", "G"}
    try:
        # Fetch bios when either handedness or official position is missing.
        # Position is needed to join the permanent goalie concession ledger to
        # forward/defense identity; cached hand values must not suppress that join.
        payload = fetch(bios_url) if (required - cached_ids or position_required) else {'data': []}
        rows = payload.get("data") if isinstance(payload, dict) else None
        if not isinstance(rows, list):
            raise ValueError("NHL Stats skater bios response has no data list")
        for row in rows:
            pid = str(row.get("playerId") or "")
            hand = str(row.get("shootsCatches") or "").strip().upper()
            position = str(row.get("positionCode") or row.get("position") or "").strip().upper()
            if isinstance(row.get("position"), dict):
                position = str(row["position"].get("code") or position).strip().upper()
            if pid in required and pid not in cached_ids and hand in {"L", "R"}:
                if pid in by_id and by_id[pid][0] != hand:
                    ambiguous.add(pid)
                else:
                    by_id[pid] = (hand, bios_url, None)
            if pid in position_required and position in valid_positions:
                position_by_id[pid] = (position, bios_url, None)
        for pid in ambiguous:
            by_id.pop(pid, None)
        batch_at = observed_at()
        by_id = {
            pid: (hand, source, old_at or batch_at)
            for pid, (hand, source, old_at) in by_id.items()
        }
        position_by_id = {
            pid: (position, source, old_at or batch_at)
            for pid, (position, source, old_at) in position_by_id.items()
        }
    except (OSError, ValueError, KeyError, TypeError) as error:
        batch_error = str(error)
        by_id = {pid: value for pid,value in (saved_hands or {}).items() if pid in required}
        position_by_id = {}

    missing = sorted((required - set(by_id)) | (position_required - set(position_by_id)))
    def landing(pid):
        url = f"{NHL}/player/{pid}/landing"
        try:
            payload = fetch(url) or {}
            hand = str(payload.get("shootsCatches") or "").strip().upper()
            position = payload.get("positionCode") or payload.get("position")
            if isinstance(position, dict):
                position = position.get("code")
            position = str(position or "").strip().upper()
            if hand not in {"L", "R"} and position not in valid_positions:
                raise ValueError("player landing has neither an L/R hand nor an official position")
            return pid, (hand if hand in {"L", "R"} else None, url, observed_at(),
                         position if position in valid_positions else None), None
        except (OSError, ValueError, KeyError, TypeError) as error:
            return pid, None, str(error)

    fallback_errors = {}
    if missing:
        with ThreadPoolExecutor(max_workers=max(1, min(workers, len(missing)))) as pool:
            for pid, result, error in pool.map(landing, missing):
                if result:
                    hand, source, stamp, position = result
                    if hand:
                        by_id[pid] = (hand, source, stamp)
                    if position:
                        position_by_id[pid] = (position, source, stamp)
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
        if pid in position_by_id:
            position, source, stamp = position_by_id[pid]
            row["position"] = position
            row["position_source"] = source
            row["position_published_at"] = stamp
            row["position_source_type"] = (
                "NHL_STATS_REST_SKATER_BIOS" if source == bios_url else "NHL_PLAYER_LANDING"
            )
        elif row.get("position"):
            row["position_source"] = row.get("position_source") or row.get("source")
            row["position_published_at"] = row.get("position_published_at") or row.get("published_at")
            row["position_source_type"] = row.get("position_source_type") or "OFFICIAL_ROSTER_FIELD"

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
        "position_matched_count": len(position_by_id),
        "position_required_count": len(position_required),
        "missing_position_player_ids": sorted(position_required - set(position_by_id)),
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


def derive_projected_route_inputs(ledger, roster):
    """Project historical scorer/assist roles only onto a sourced current line unit.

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
                or not goal.get("finishingAction") or not goal.get("goalieTarget")):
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
                    setup_ids=[]
                    for assist_id in (goal.get("assist1PlayerId"),goal.get("assist2PlayerId")):
                        if not assist_id:
                            continue
                        for assist in current.get((gid,str(assist_id)),[]):
                            assist_units=assist.get("projected_units") or ([assist.get("projected_unit")] if assist.get("projected_unit") else [])
                            if str(assist.get("team"))==team and unit in [str(x) for x in assist_units]:
                                assist_source=(
                                    (assist.get("unit_source_by_unit") or {}).get(unit)
                                    or assist.get("unit_source") or assist.get("source")
                                )
                                assist_at=(
                                    (assist.get("unit_published_at_by_unit") or {}).get(unit)
                                    or assist.get("unit_published_at") or assist.get("published_at")
                                )
                                add_role(gid,team,unit,assist_id,"setup",
                                         assist_source,assist_at,
                                         goal_ref,annotation_source)
                                setup_ids.append(str(assist_id))
                    key=(gid,team,pid,goal_ref["gameId"],goal_ref["eventId"],unit)
                    if key in opportunity_keys:
                        continue
                    opportunity_keys.add(key)
                    opportunities.append({
                        "game_id":gid,"team":team,"unit":unit,
                        "start_utc":game["start_utc"],"date":slate_day,
                        "mode":"projected","confirmed":False,
                        "finishing_role":"finisher","action":goal["finishingAction"],
                        "goalie_target":goal["goalieTarget"],
                        "shooting_orientation":None,
                        "creation":goal.get("delivery"),
                        "opportunity_origin":goal.get("opportunityOrigin"),
                        "defensive_breakdown":goal.get("defensiveBreakdown"),
                        "source":annotation_source,"published_at":published.isoformat(),
                        "deployment_source":unit_source,
                        "historical_goal_reference":goal_ref,
                        "historical_goalie_id":str(goal.get("goalieId") or ""),
                        "setup_role":"setup" if setup_ids else None,
                        "setup_player_ids":sorted(set(setup_ids)),
                        "unit_kind":"PP" if unit.startswith("PP:") else "EV",
                        "role_projection_method":"HISTORICAL_CREDITED_GOAL_CHAIN_JOINED_TO_DATED_PROJECTED_LINE_UNIT",
                        "not_current_role_confirmation":True,
                    })
    return opportunities,deployments


def attach_scouting_fallback_profiles(permanent_profiles, scouting, attacking_roster):
    """Attach already-sourced scouting profiles when the static G0-G3 file has no ID.

    This is a profile join, not a new scouting classification. Unknown fields
    remain unknown; exact NHL EDGE and credited-goal receipts stay in the
    attached scouting profile.
    """
    from collections import Counter
    skaters = permanent_profiles.setdefault("skaters", {})
    attached = []
    for player in attacking_roster:
        pid = str(player.get("player_id") or "")
        if not pid or pid in skaters:
            continue
        profile = (scouting.get("skaters") or {}).get(pid)
        if not profile:
            continue
        hands = [h for h in profile.get("hands", [])
                 if h.get("hand") in ("L", "R") and h.get("source") and h.get("published_at")]
        hand_values = {h["hand"] for h in hands}
        position = player.get("position") or profile.get("position")
        position_code = str(position or "").strip().upper()
        position_group = profile.get("position_group") or (
            "defense" if position_code in {"D", "DEFENSE", "DEFENSEMAN"}
            else "forward" if position_code in {"C", "L", "R", "LW", "RW", "F", "FORWARD"}
            else "goalie" if position_code in {"G", "GOALIE"} else None
        )
        goals = profile.get("goals", [])
        labels = sorted((profile.get("documented_archetypes") or {}).keys())
        skaters[pid] = {
            "player_id": pid,
            "name": player.get("player") or profile.get("name"),
            "team": player.get("team") or profile.get("team"),
            "position": position or None,
            "position_group": position_group,
            "position_source": player.get("position_source") or profile.get("position_source"),
            "position_published_at": player.get("position_published_at") or profile.get("position_published_at"),
            "shooting_hand": next(iter(hand_values)) if len(hand_values) == 1 else None,
            "handedness_evidence": hands,
            "documented_archetype_labels": labels,
            "documented_archetype_evidence": [
                {
                    "gameId": e.get("gameId"), "eventId": e.get("eventId"),
                    "label": e.get("shooterArchetype"),
                    "source": e.get("shooterArchetypeSource"),
                    "edgeArea": e.get("edgeArea"),
                    "edgeAreaSource": e.get("edgeAreaSource"),
                }
                for e in goals if e.get("shooterArchetype") and e.get("shooterArchetypeSource")
            ],
            "observed_finishing_actions": profile.get("finishing_actions", {}),
            "observed_shot_types": dict(Counter(
                e.get("officialShotType") for e in goals if e.get("officialShotType")
            )),
            "goal_events": goals,
            "scouting_edge_profile": profile.get("edge"),
            "profile_sources": {
                "scouting": "persistent NHL official credited-goal/PBP scouting ledger",
                "handedness": sorted({h.get("source") for h in hands if h.get("source")}),
                "position": player.get("position_source") or profile.get("position_source"),
                "edge": (profile.get("edge") or {}).get("source"),
            },
            "profile_origin": "SCOUTING_LEDGER_FALLBACK",
        }
        attached.append(pid)
    return {
        "attached_player_ids": sorted(attached),
        "attached_count": len(attached),
        "permanent_profile_count_before_fallback": len(skaters) - len(attached),
        "permanent_profile_count_after_fallback": len(skaters),
    }


def execute(capture, evidence, mode, input_snapshot_dir=None):
    # Research the complete eligible roster before any G2 decision.
    from unrestricted.g2_player_research import collect_player_goals
    from unrestricted.nhl_recap_evidence import collect_annotations
    from unrestricted.permanent_gate_evidence import collect_goalie_edge, target_lane
    from zoneinfo import ZoneInfo
    import os
    from nhl_true_blender_engine.scouting_ledger import load as load_scouting
    scouting_path = Path(os.environ.get("BLENDER_EVIDENCE_CACHE", ".blender-evidence-cache")) / "g2-scouting-ledger.json"
    saved = load_scouting(scouting_path, capture["observed_at"], capture["date"])
    permanent_profiles = {}
    permanent_path = Path(__file__).resolve().parents[1] / "data" / "permanent-player-profiles-g0-g3.json"
    if permanent_path.exists():
        try:
            permanent_profiles = json.loads(permanent_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            permanent_profiles = {}
    # A current-day permanent aggregate must never leak into an earlier replay.
    permanent_as_of = str(permanent_profiles.get("as_of") or "")
    if permanent_as_of and capture["date"] < permanent_as_of:
        permanent_profiles = {"version": permanent_profiles.get("version"),
                              "as_of": permanent_as_of, "goalies": {}, "skaters": {}}
    saved_hands = {}
    for pid, profile in saved.get("skaters",{}).items():
        hands = [h for h in profile.get("hands",[]) if h.get("hand") in ("L","R") and h.get("source") and h.get("published_at") and instant(h["published_at"]) <= instant(capture["observed_at"])]
        if hands and len({h["hand"] for h in hands}) == 1:
            h = max(hands, key=lambda h: instant(h["published_at"]))
            saved_hands[pid] = (h["hand"],h["source"],h["published_at"])
    # Current EDGE data must never be imported into a historical replay.
    edge_profiles, edge_errors = ({}, [])
    if capture["date"] >= datetime.now(ZoneInfo("America/New_York")).date().isoformat():
        edge_profiles = {pid:p["edge"] for pid,p in saved.get("goalies",{}).items() if p.get("edge",{}).get("areas")}
        missing_games = [{**g, **{k: None for k in ("home_goalie","away_goalie") if str(g.get(k)) in edge_profiles}} for g in evidence.get("games",[])]
        fresh, edge_errors = collect_goalie_edge(missing_games, capture["date"], official_json, utc_now)
        edge_profiles.update(fresh)
    else:
        edge_profiles = evidence.get("goalie_edge_profiles", {})
    # Reuse the permanent player ledger for saved goalie-zone profiles.
    # Prefer a newer live EDGE receipt; use the permanent receipt where the
    # current cache has no profile or only an older one.
    for pid, profile in permanent_profiles.get("goalies", {}).items():
        latest = profile.get("latest_goalie_edge_zone_profile") or {}
        zones = latest.get("zones") or {}
        areas = {}
        for area, row in zones.items():
            if not isinstance(row, dict):
                continue
            areas[area] = {
                "shotsAgainst": int(row.get("shots") or 0),
                "saves": int(row.get("saves") or 0),
                "goalsAgainst": int(row.get("goals") or 0),
                "savePctg": row.get("save_pct") if row.get("save_pct") is not None else 1,
                "leaguePercentile": row.get("league_percentile") if row.get("league_percentile") is not None else 1,
            }
        if not areas:
            continue
        candidate = {
            "areas": areas,
            "source": latest.get("source"),
            "published_at": latest.get("as_of"),
            "permanent_ledger_version": permanent_profiles.get("version"),
        }
        current = edge_profiles.get(str(pid))
        try:
            current_time = instant(current.get("published_at")) if current else None
        except (TypeError, ValueError):
            current_time = None
        try:
            candidate_time = instant(candidate.get("published_at"))
        except (TypeError, ValueError):
            candidate_time = None
        if not current or not current.get("areas") or (
            candidate_time and (not current_time or candidate_time > current_time)
        ):
            edge_profiles[str(pid)] = candidate

    attacking_roster = []
    target_lanes = {}
    for game in evidence.get("games", []):
        target, _ = target_lane(game, edge_profiles)
        if target:
            target_lanes[str(game["game_id"])] = target["lane"]
            attacking_roster.extend(p for p in evidence.get("roster", [])
                if str(p.get("game_id")) == str(game["game_id"]) and p.get("team") == game.get(target["side"] + "_team"))
    cached_edge = {
        pid: p["edge"] for pid, p in saved.get("skaters", {}).items()
        if p.get("edge", {}).get("areas")
    }
    research_roster = [
        p for p in attacking_roster if str(p["player_id"]) not in cached_edge
    ]
    # Reuse the saved shooter/goal-origin profiles first. Only players without
    # a saved NHL EDGE origin profile enter the expanded research collectors.
    if research_roster:
        new_goals, extra_games, g2_coverage = collect_player_goals(
            research_roster, capture["historicalOfficialPbpEvents"], capture["date"]
        )
        capture["historicalOfficialPbpEvents"].extend(new_goals)
        if extra_games:
            annotations, errors = collect_annotations(extra_games, new_goals)
            capture["historical_goal_annotations"].extend(annotations)
            capture.setdefault("recap_errors", []).extend(errors)
    else:
        new_goals, extra_games = [], []
        g2_coverage = {"requested_player_count": 0, "players": {},
                       "saved_profile_reuse_count": len(attacking_roster)}
    capture["observed_at"] = utc_now()
    from unrestricted.g2_expanded_research import expand
    g2_coverage["expanded_research"] = (
        expand(capture, research_roster, target_lanes, reuse_path=scouting_path)
        if research_roster else {
            "evaluated_ids": [], "resolved_ids": [], "unresolved_ids": [],
            "initial_unresolved": [], "passes": [], "reused_events": 0,
        }
    )
    from unrestricted.g2_moneypuck import collect_and_join
    g2_coverage["moneypuck_goal_events"] = (
        collect_and_join(capture, research_roster, utc_now)
        if research_roster else {"requested_player_count": 0, "saved_profile_reuse_count": len(attacking_roster)}
    )
    g2_coverage["permanent_profile_reuse"] = {
        "attacking_roster_count": len(attacking_roster),
        "saved_edge_profiles_reused": len(attacking_roster) - len(research_roster),
        "players_researched": [str(p["player_id"]) for p in research_roster],
        "repeat_research_skipped_for_saved_profiles": True,
    }
    capture["observed_at"] = utc_now()
    ledger, roster = build_ledger(capture, evidence, mode)
    ledger["g2_research_coverage"] = g2_coverage
    from unrestricted.g2_edge_research import collect as collect_skater_edge, merge_scouting_events
    ledger["g2_scouting_join"] = merge_scouting_events(ledger, roster)
    needed = research_roster
    if needed:
        fresh_edge, ledger["skater_edge_coverage"] = collect_skater_edge(needed, capture["date"])
    else:
        fresh_edge, ledger["skater_edge_coverage"] = {}, {
            "requested_player_count": 0, "reused": len(attacking_roster),
            "source": "saved scouting ledger NHL EDGE profiles",
        }
    ledger["skater_edge_profiles"] = {**cached_edge, **fresh_edge}
    ledger["skater_edge_coverage"]["reused"] = len({str(p["player_id"]) for p in attacking_roster} & set(cached_edge))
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
    ledger["permanent_g0_g2"] = bool(permanent_profiles.get("skaters") or permanent_profiles.get("goalies"))
    handedness_coverage = collect_handedness(
        roster, ledger["historicalOfficialPbpEvents"], capture["date"], saved_hands=saved_hands
    )
    if handedness_coverage.get("observed_at"):
        capture["observed_at"] = max(capture["observed_at"], handedness_coverage["observed_at"], key=instant)
        ledger["as_of"] = capture["observed_at"]
    from nhl_true_blender_engine.scouting_ledger import save as save_scouting
    scouting_coverage = save_scouting(ledger, roster, scouting_path)
    try:
        full_scouting_ledger = json.loads(scouting_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        full_scouting_ledger = saved
    ledger["scouting_ledger"] = full_scouting_ledger
    fallback_coverage = attach_scouting_fallback_profiles(
        permanent_profiles, full_scouting_ledger, attacking_roster
    )
    ledger["permanent_player_profiles"] = permanent_profiles
    ledger["permanent_g0_g2"] = bool(permanent_profiles.get("skaters") or permanent_profiles.get("goalies"))
    ledger["permanent_player_profile_attachment"] = fallback_coverage
    ledger["scouting_ledger_coverage"] = scouting_coverage
    if input_snapshot_dir is not None:
        snapshot_scouting = input_snapshot_dir / "scouting-ledger.json"
        snapshot_scouting.parent.mkdir(parents=True, exist_ok=True)
        snapshot_scouting.write_text(
            json.dumps(full_scouting_ledger, separators=(",", ":")), encoding="utf-8"
        )
    derived_opportunities, derived_deployments = ([], [])
    if mode == "projected":
        derived_opportunities, derived_deployments = derive_projected_route_inputs(ledger, roster)
        ledger["opportunities"].extend(derived_opportunities)
        ledger["deployments"].extend(derived_deployments)
    runner = Path(__file__).with_name("run_g0_g10.py")
    with TemporaryDirectory(prefix="blender-inputs-") as tmp:
        path = Path(tmp)
        ledger_path, roster_path = path / "ledger.json", path / "roster.json"
        ledger_path.write_text(json.dumps(ledger), encoding="utf-8")
        roster_path.write_text(json.dumps(roster), encoding="utf-8")
        if input_snapshot_dir is not None:
            input_snapshot_dir.mkdir(parents=True, exist_ok=True)
            (input_snapshot_dir / "ledger.json").write_bytes(ledger_path.read_bytes())
            (input_snapshot_dir / "roster.json").write_bytes(roster_path.read_bytes())
        completed = subprocess.run(
            [sys.executable, str(runner), str(ledger_path), str(roster_path), capture["date"]],
            capture_output=True, text=True, check=True,
        )
        result = json.loads(completed.stdout)
    canonical = json.dumps([ledger, roster], sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    fingerprint = sha256(canonical.encode("utf-8")).hexdigest()
    result["engine"] = "unrestricted-g0-g10"
    result["run_id"] = f'{capture["date"]}.{mode}.{fingerprint[:24]}'
    result["input_sha256"] = fingerprint
    result["official_input_capture"] = {
        "observed_at": capture["observed_at"],
        "source_snapshot_sha256": evidence.get("source_snapshot_sha256"),
        "source_snapshot_game_count": evidence.get("source_snapshot_game_count"),
        "source_snapshot_issues": evidence.get("source_snapshot_issues", []),
        "projected_lineup_source": capture.get("projected_lineup_source"),
        "scheduled_game_ids": capture["scheduled_game_ids"],
        "credited_goal_count": len(capture["historicalOfficialPbpEvents"]),
        "handedness_coverage": handedness_coverage,
        "scouting_ledger_coverage": scouting_coverage,
        "permanent_player_ledger_coverage": {
            "version": permanent_profiles.get("version"),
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
    return result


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
    args = parser.parse_args()
    capture = collect(args.slate_date, args.lookback, recaps=True)
    if args.game_id:
        selected = [g for g in capture["official_schedule"] if str(g["game_id"]) == str(args.game_id)]
        if len(selected) != 1:
            raise ValueError(f"requested game ID {args.game_id} is not uniquely present on the official {args.slate_date} schedule")
        capture["official_schedule"] = selected
        capture["scheduled_game_ids"] = [str(selected[0]["game_id"])]
    evidence = json.loads(args.evidence.read_text(encoding="utf-8")) if args.evidence else {}
    if args.mode == "projected" and args.source_snapshot:
        snapshot=json.loads(args.source_snapshot.read_text(encoding="utf-8"))
        evidence=evidence_from_source_snapshot(snapshot,capture,args.mode)
        capture["projected_lineup_errors"]=evidence.get("source_snapshot_issues",[])
        capture["projected_lineup_source"]="ORIGINAL_FROZEN_OFFICIAL_SOURCE_SNAPSHOT"
        capture["observed_at"]=utc_now()
    elif args.mode == "projected" and not args.evidence:
        games, roster, issues = projected_games(capture, whole_slate=True)
        capture["projected_lineup_errors"] = issues
        capture["observed_at"] = utc_now()
        evidence = {"date":args.slate_date,"mode":args.mode,"games":games,"roster":roster,"whole_slate":True}
    result = execute(capture, evidence, args.mode, args.input_snapshot_dir)
    encoded = json.dumps(result, indent=2) + "\n"
    if args.output:
        with args.output.open("x", encoding="utf-8") as f:
            f.write(encoded)
    else:
        sys.stdout.write(encoded)


if __name__ == "__main__":
    main()

