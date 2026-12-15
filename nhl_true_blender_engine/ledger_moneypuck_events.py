"""Attach MoneyPuck shot observations to exact, already-credited NHL goals."""
from collections import Counter, defaultdict
import csv
import hashlib
import io
import math
import zipfile

SOURCE = "https://moneypuck.com/data.htm"
REQUIRED = {
    "season", "game_id", "shotID", "event", "goal", "period", "time",
    "shooterPlayerId", "goalieIdForShot", "shotOnEmptyNet", "shotType",
    "arenaAdjustedXCord", "arenaAdjustedYCord", "shotRebound", "shotRush",
    "lastEventCategory", "lastEventTeam", "team", "timeSinceLastEvent",
}


def _pid(value):
    s = str(value or "").strip()
    return "" if s.lower() in {"", "0", "na", "nan", "none", "-1"} else s


def _yes(value):
    return str(value).lower() in {"1", "1.0", "true"}


def _flag(value):
    s = str(value).strip().lower()
    if s in {"1", "1.0", "true"}:
        return True
    if s in {"0", "0.0", "false"}:
        return False
    return None


def _number(value):
    try:
        n = float(value)
        return n if math.isfinite(n) else None
    except (TypeError, ValueError):
        return None


def _key(event):
    minutes, seconds = map(int, event["timeInPeriod"].split(":"))
    return (str(event["gameId"]), int(event["period"]), 60 * minutes + seconds,
            str(event["shooterId"]), _pid(event.get("goalieId")), event.get("emptyNet"))


def _observation(row):
    x = _number(row["arenaAdjustedXCord"])
    y = _number(row["arenaAdjustedYCord"])
    origin = [x, y] if x is not None and y is not None and abs(x) <= 100 and abs(y) <= 43 else None
    return {
        "source": SOURCE,
        "providerShotId": row["shotID"],
        "recordedShotType": row["shotType"] or None,
        "releaseXYFeet": origin,
        "rebound": _flag(row["shotRebound"]),
        "rush": _flag(row["shotRush"]),
        "previousEvent": row["lastEventCategory"] or None,
        "previousEventSameTeam": bool(row["team"] and row["team"] == row["lastEventTeam"]),
        "secondsSincePrevious": _number(row["timeSinceLastEvent"]),
    }


def _archetype(obs, official):
    if official.get("emptyNet") is not False:
        return None
    t = obs["secondsSincePrevious"]
    if (obs["rebound"] and obs["previousEvent"] == "SHOT" and obs["previousEventSameTeam"]
            and t is not None and 0 < t <= 3):
        return "rebound_finisher"
    xy = obs["releaseXYFeet"]
    # A tightly bounded net-front release plus a direct credited tip/redirect,
    # not all deflections, including saves, traffic or defender touches.
    if (xy and 82 <= abs(xy[0]) <= 89 and abs(xy[1]) <= 7
            and obs["recordedShotType"] in {"TIP", "DEFL"}
            and str(official.get("officialShotType", "")).lower() in {"tip-in", "deflected"}):
        return "net_front_redirector"
    # A provider rush flag alone cannot verify who carried the puck or its lane.
    return None


def attach(snapshot, archive_bytes, year):
    official = {}
    for card in snapshot["skaters"].values():
        for event in card.get("official_goal_events", ()):
            key = _key(event)
            official.setdefault(key, []).append(event)
    game_ids = {key[0] for key in official}
    short = defaultdict(set)
    for game in game_ids:
        if len(game) == 10 and game[:6] == f"{year}02" and game.isdigit():
            short[str(int(game[4:]))].add(game)
    shots = defaultdict(list)
    with zipfile.ZipFile(io.BytesIO(archive_bytes)) as archive:
        names = [f for f in archive.namelist() if f.rsplit("/", 1)[-1] == f"shots_{year}.csv"]
        if len(names) != 1:
            raise ValueError("Expected exactly one current-season MoneyPuck shots table")
        with archive.open(names[0]) as stream:
            reader = csv.DictReader(io.TextIOWrapper(stream, encoding="utf-8-sig", newline=""))
            if not reader.fieldnames or not REQUIRED <= set(reader.fieldnames):
                raise ValueError("Current-season MoneyPuck shot export schema changed")
            for row in reader:
                if row["season"] != str(year) or row["event"] != "GOAL" or not _yes(row["goal"]):
                    continue
                game = row["game_id"]
                if game not in game_ids:
                    candidates = short.get(game, set())
                    if len(candidates) != 1:
                        continue
                    game = next(iter(candidates))
                if not (row["period"].isdigit() and row["time"].isdigit() and row["shotID"]):
                    continue
                period = int(row["period"])
                time = int(row["time"]) - 1200 * (period - 1)
                k = (game, period, time, row["shooterPlayerId"], _pid(row["goalieIdForShot"]),
                     _flag(row["shotOnEmptyNet"]))
                shots[k].append(row)
    mirror = defaultdict(list)
    for role in ("skaters", "goalies"):
        for card in snapshot[role].values():
            for view in ("official_goal_events", "joined_goal_events"):
                for event in card.get(view, ()):
                    if all(event.get(k) not in (None, "") for k in ("gameId", "eventId", "period", "timeInPeriod", "shooterId")):
                        mirror[(_key(event), str(event["eventId"]))].append(event)
    counts = Counter()
    for key, records in official.items():
        if len(records) != 1 or len(shots.get(key, ())) != 1:
            counts["unmatched_or_ambiguous"] += len(records)
            continue
        event = records[0]
        rows = mirror[(key, str(event["eventId"]))]
        if len(rows) != (2 if event.get("emptyNet") is True else 4):
            counts["incomplete_mirrors"] += 1
            continue
        obs = _observation(shots[key][0])
        counts["exact_linked_goals"] += 1
        counts["release_coordinates"] += bool(obs["releaseXYFeet"])
        existing = any(r.get("shooterArchetype") or r.get("shooterArchetypeSource")
                       or "shooterArchetype" in (r.get("ledgerRejectedLegacyFields") or {})
                       or any(v.get("field") == "shooterArchetype" and not v.get("resolved", False)
                              for v in [*(r.get("field_conflicts") or []), *(r.get("field_reviews") or [])])
                       for r in rows)
        category = _archetype(obs, event) if not existing else None
        if category:
            obs["archetypeBasis"] = ("MoneyPuck recorded a rebound within three seconds of a same-team shot on goal"
                                    if category == "rebound_finisher"
                                    else "Credited tip or deflection with MoneyPuck release coordinates immediately in front of the net")
            counts[category] += 1
        for r in rows:
            r["moneyPuckGoalEvidence"] = dict(obs)
            if category:
                r["shooterArchetype"] = category
                r["shooterArchetypeSource"] = SOURCE
    for role in ("skaters", "goalies"):
        for card in snapshot[role].values():
            events = card.get("joined_goal_events", ())
            fields = card.setdefault("field_coverage", {})
            fields["documented_archetype_events"] = sum(bool(r.get("shooterArchetype") and r.get("shooterArchetypeSource")) for r in events)
            fields["moneypuck_goal_event_observations"] = sum(bool(r.get("moneyPuckGoalEvidence")) for r in events)
    snapshot["moneypuck_goal_event_coverage"] = {
        "source": SOURCE, "season": f"{year}{year + 1}",
        "archive_sha256": hashlib.sha256(archive_bytes).hexdigest(),
        "goal_identity_not_changed": True, "release_is_not_net_entry": True,
        **dict(counts),
    }
    return snapshot
