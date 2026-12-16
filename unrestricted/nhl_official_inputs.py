"""Collect official schedule + credited goals. No projected roster or net-entry guesses.

This is an input collector, not a selector. It intentionally emits no Core.
Use with dated live observations of deployments and annotated goal-play evidence.
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from urllib.request import Request, urlopen
from urllib.error import HTTPError
from time import sleep

if __package__:
    from .permanent_gate_evidence import strength
else:
    from permanent_gate_evidence import strength

NHL = "https://api-web.nhle.com/v1"
FINAL_STATES = {"OFF", "FINAL"}


def utc_now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def official_json(url):
    # Only final, reconciled historical PBP is cached. Live schedule and roster
    # requests always remain fresh.
    try:
        from . import evidence_cache as cache
    except ImportError:
        import evidence_cache as cache
    historical = url.startswith(NHL+"/gamecenter/") and url.endswith("/play-by-play")
    if historical:
        old=cache.read("final-pbp",url,30)
        if old is not None:
            try:
                normalize_goals(old, url.split("/")[-2], old["gameDate"], utc_now(), url)
                return old
            except (ValueError, KeyError, TypeError):
                pass
    req = Request(url, headers={"User-Agent": "Blender/1.0", "Accept": "application/json"})
    with open_public(req, timeout=12) as response:
        payload = json.load(response)
    if historical and payload.get("gameState") in FINAL_STATES:
        normalize_goals(payload, url.split("/")[-2], payload["gameDate"], utc_now(), url)
        cache.write("final-pbp",url,payload)
    return payload


def open_public(request, timeout):
    """Retry once at the server's requested delay, without bypassing limits."""
    try:
        return urlopen(request, timeout=timeout)
    except HTTPError as error:
        pause = error.headers.get("Retry-After", "")
        if error.code not in (429, 503) or not pause.isdecimal() or int(pause)>15:
            raise
        error.close()
        sleep(max(1, int(pause)))
        return urlopen(request, timeout=timeout)


def side(team):
    return {"id": team["id"], "abbrev": team["abbrev"]}


def normalize_schedule(payload, slate_day, observed, source):
    if payload.get("currentDate") != slate_day or not isinstance(payload.get("games"), list):
        raise ValueError(f"schedule date or games list does not match {slate_day}")
    games = []
    for item in payload["games"]:
        if item.get("gameDate", slate_day) != slate_day:
            raise ValueError("a schedule game is from a different slate")
        start = datetime.fromisoformat(item["startTimeUTC"].replace("Z", "+00:00"))
        if start.tzinfo is None:
            raise ValueError("schedule time has no time zone")
        games.append({
            "game_id": str(item["id"]), "date": slate_day, "start_utc": item["startTimeUTC"],
            "home_team": item["homeTeam"]["abbrev"], "away_team": item["awayTeam"]["abbrev"],
            "home_team_id": item["homeTeam"]["id"], "away_team_id": item["awayTeam"]["id"],
            "game_state": item.get("gameState"), "schedule_state": item.get("gameScheduleState"),
            "source": source, "observed_at": observed,
        })
    if len({g["game_id"] for g in games}) != len(games):
        raise ValueError("official schedule contains duplicate game IDs")
    return games


def normalize_goals(payload, game_id, game_day, observed, source):
    if (str(payload.get("id")) != str(game_id) or payload.get("gameDate") != game_day
            or payload.get("gameState") not in FINAL_STATES or not isinstance(payload.get("plays"), list)):
        raise ValueError(f"not a final play-by-play for {game_day}/{game_id}")
    home, away = side(payload["homeTeam"]), side(payload["awayTeam"])
    opponent = {home["id"]: away, away["id"]: home}
    results = []
    player_names = {r.get("playerId"): (r.get("lastName") or {}).get("default")
                    for r in payload.get("rosterSpots", [])}
    seen = set()
    for play in payload["plays"]:
        period = play.get("periodDescriptor", {})
        if play.get("typeDescKey") != "goal" or period.get("periodType") not in {"REG", "OT"}:
            continue
        d = play.get("details", {})
        scorer, team = d.get("scoringPlayerId"), d.get("eventOwnerTeamId")
        event_id = play.get("eventId")
        if not scorer or team not in opponent or event_id is None or event_id in seen:
            raise ValueError(f"incomplete/duplicate credited goal in {game_id}/{event_id}")
        seen.add(event_id)
        goalie = d.get("goalieInNetId")
        situation = str(play.get("situationCode") or "")
        # Situation code is away goalie, away skaters, home skaters, home goalie.
        # Never infer an empty net merely because an event has no goalie ID.
        opposing_goalie_digit = situation[-1 if team == away["id"] else 0] if len(situation) == 4 else ""
        empty = opposing_goalie_digit == "0" or d.get("emptyNet") is True
        row = {
            "type": "goal", "credited": True, "gameId": str(game_id), "eventId": event_id,
            "date": game_day, "shooterId": scorer, "ownerTeamId": team,
            "scorer_last_name": player_names.get(scorer),
            "againstTeamId": opponent[team]["abbrev"], "againstOfficialTeamId": opponent[team]["id"],
            "goalieId": None if empty else goalie, "emptyNet": empty if (empty or goalie) else None,
            "assist1PlayerId": d.get("assist1PlayerId"), "assist2PlayerId": d.get("assist2PlayerId"),
            "assistIds": [d[k] for k in ("assist1PlayerId", "assist2PlayerId") if d.get(k)],
            "officialShotType": d.get("shotType"), "shot_origin_xy": [d.get("xCoord"), d.get("yCoord")],
            "period": period.get("number"), "time_in_period": play.get("timeInPeriod"),
            "replay_url": play.get("pptReplayUrl"), "highlight_url": d.get("highlightClipSharingUrl"),
            "source": source, "observed_at": observed,
        }
        documented_strength = strength(situation, team == home["id"])
        if documented_strength and row["emptyNet"] is False:
            row["strength"] = documented_strength
            row["situationCode"] = situation
        # Capture what the source actually said, not a guessed creation or goalie target.
        if d.get("shotType") in {"tip-in", "deflected"}:
            row["official_deflection"] = d["shotType"]
        results.append(row)
    # Official games may add one shootout tally to the displayed score, but
    # regulation/overtime goals must reconcile exactly with each team's total.
    counts = Counter(x["ownerTeamId"] for x in results)
    for which, tm in (("homeTeam", home), ("awayTeam", away)):
        expected = payload[which].get("score")
        shootout = payload.get("gameOutcome", {}).get("lastPeriodType") == "SO"
        other = away if which == "homeTeam" else home
        other_score = payload["awayTeam" if which == "homeTeam" else "homeTeam"].get("score")
        if isinstance(expected, int) and shootout and isinstance(other_score, int) and expected > other_score:
            expected -= 1
        if isinstance(expected, int) and counts[tm["id"]] != expected:
            raise ValueError(f"credited goals do not reconcile with final score: {game_id}/{tm['abbrev']}")
    return results


def collect(slate_day, lookback, workers=5, fetch=official_json, recaps=False):
    ref = date.fromisoformat(slate_day)
    if not 0 <= lookback <= 60:
        raise ValueError("lookback must be from 0 to 60 days")
    failures = []

    def fetch_day(day):
        url = f"{NHL}/score/{day}"
        return normalize_schedule(fetch(url), day, utc_now(), url)

    today = fetch_day(slate_day)
    previous = []
    for i in range(1, lookback + 1):
        day = (ref - timedelta(days=i)).isoformat()
        try:
            previous.extend(fetch_day(day))
        except (OSError, ValueError, KeyError, TypeError) as error:
            failures.append({"kind": "schedule", "date": day, "error": str(error)})
    final = [g for g in previous if g["game_state"] in FINAL_STATES]

    def fetch_game(g):
        url = f"{NHL}/gamecenter/{g['game_id']}/play-by-play"
        try:
            return normalize_goals(fetch(url), g["game_id"], g["date"], utc_now(), url), None
        except (OSError, ValueError, KeyError, TypeError) as error:
            return [], {"kind": "play_by_play", "game_id": g["game_id"], "date": g["date"], "error": str(error)}

    goals = []
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for rows, error in pool.map(fetch_game, final):
            goals.extend(rows)
            if error is not None:
                failures.append(error)
    annotations, recap_errors = [], []
    if recaps:
        if __package__:
            from .nhl_recap_evidence import collect_annotations
        else:
            from nhl_recap_evidence import collect_annotations
        annotations, recap_errors = collect_annotations(final, goals, workers=workers)
    return {
        "date": slate_day, "observed_at": utc_now(), "official_schedule": today,
        "historical_goal_annotations": annotations, "recap_errors": recap_errors,
        "scheduled_game_ids": [g["game_id"] for g in today],
        "historicalOfficialPbpEvents": goals,
        "lookback_days": lookback, "final_games_requested": len(final), "collection_errors": failures,
        "missing_from_source": ["confirmed/projected active skaters", "starting-goalie verification",
                                "current deployment", "creation and defensive annotations", "net-entry evidence"],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("slate_date")
    parser.add_argument("--lookback", type=int, default=1)
    parser.add_argument("--output")
    parser.add_argument("--nhl-recaps", action="store_true")
    args = parser.parse_args()
    output = collect(args.slate_date, args.lookback, recaps=args.nhl_recaps)
    encoded = json.dumps(output, indent=2) + "\n"
    if args.output:
        with open(args.output, "x", encoding="utf-8") as f:
            f.write(encoded)
    else:
        sys.stdout.write(encoded)


if __name__ == "__main__":
    main()

