"""Build a reusable player-indexed scouting ledger from validated native evidence.
Never turn missing observations into a weakness or archetype."""
from collections import Counter
from datetime import datetime
from pathlib import Path
import json


def stamp(value):
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def nonempty(value):
    return value not in (None, "", [], {})


def build(ledger, roster):
    asof = stamp(ledger["as_of"])
    day = ledger["slate"]["date"]
    players = {}
    goalies = {}

    def player(pid):
        return players.setdefault(str(pid), {"hands": [], "goals": []})

    def goalie(pid):
        return goalies.setdefault(str(pid), {"concessions": []})

    def valid(source, at):
        try:
            return bool(source) and stamp(at) <= asof
        except (ValueError, TypeError, AttributeError):
            return False

    for row in roster:
        if not row.get("player_id"):
            continue
        profile = player(row["player_id"])
        if row.get("player"):
            profile["name"] = row["player"]
        if row.get("position"):
            profile["position"] = row["position"]
        hand = row.get("shoots")
        if hand in ("L", "R") and valid(row.get("shoots_source"), row.get("shoots_published_at")):
            receipt = {"hand": hand, "source": row["shoots_source"],
                       "published_at": row["shoots_published_at"]}
            if receipt not in profile["hands"]:
                profile["hands"].append(receipt)

    seen = set()
    for event in ledger.get("historicalOfficialPbpEvents", []):
        key = (str(event.get("gameId") or ""), str(event.get("eventId") or ""))
        if (not all(key) or key in seen or not event.get("credited")
                or event.get("emptyNet") is not False or not event.get("shooterId")
                or not event.get("goalieId") or not event.get("date")
                or event["date"] >= day or not valid(event.get("source"), event.get("published_at"))):
            continue
        seen.add(key)
        row = {field: event[field] for field in (
            "gameId", "eventId", "date", "source", "published_at", "shooterId", "goalieId",
            "officialShotType", "shot_origin_xy", "finishingAction", "goalieTarget",
            "opportunityOrigin", "delivery", "edgeArea", "edgeAreaSource",
            "shooterArchetype", "shooterArchetypeSource", "shooterHandedness",
            "shooterHandednessSource", "shooterHandednessPublishedAt", "shooterPosition",
            "providerOriginZone", "providerOriginSource", "providerOriginRecordId",
            "providerOriginApproximate", "defensiveBreakdown", "annotation_source",
            "official_source",
        ) if field in event}
        player(event["shooterId"])["goals"].append(row)
        goalie(event["goalieId"])["concessions"].append(row)
        hand = event.get("shooterHandedness")
        if hand in ("L", "R") and valid(event.get("shooterHandednessSource"),
                                         event.get("shooterHandednessPublishedAt")):
            receipt = {"hand": hand, "source": event["shooterHandednessSource"],
                       "published_at": event["shooterHandednessPublishedAt"]}
            if receipt not in player(event["shooterId"])["hands"]:
                player(event["shooterId"])["hands"].append(receipt)

    for pid, profile in ledger.get("goalie_edge_profiles", {}).items():
        if valid(profile.get("source"), profile.get("published_at")):
            goalie(pid)["edge"] = profile
    for pid, profile in ledger.get("skater_edge_profiles", {}).items():
        if valid(profile.get("source"), profile.get("published_at")):
            player(pid)["edge"] = profile

    for profile in players.values():
        profile["documented_archetypes"] = dict(Counter(
            event["shooterArchetype"] for event in profile["goals"]
            if event.get("shooterArchetype") and event.get("shooterArchetypeSource")
            and event.get("edgeArea") and event.get("edgeAreaSource")
        ))
        profile["finishing_actions"] = dict(Counter(
            event["finishingAction"] for event in profile["goals"] if event.get("finishingAction")
        ))
    for profile in goalies.values():
        profile["net_entry_concessions"] = dict(Counter(
            event["goalieTarget"] for event in profile["concessions"] if event.get("goalieTarget")
        ))
    return {"schema_version": 1, "as_of": ledger["as_of"], "date": day,
            "skaters": players, "goalies": goalies}


def merge(previous, current):
    """Union dated player/event evidence without dropping prior profiles or EDGE areas."""
    data = json.loads(json.dumps(current))
    if not isinstance(previous, dict):
        return data

    for group, event_field in (("skaters", "goals"), ("goalies", "concessions")):
        for pid, old in (previous.get(group) or {}).items():
            profile = data[group].setdefault(str(pid), {})
            combined = {}
            unkeyed = 0
            for event in (old.get(event_field) or []) + (profile.get(event_field) or []):
                key = (str(event.get("gameId") or ""), str(event.get("eventId") or ""))
                if not all(key):
                    unkeyed += 1
                    key = ("__unkeyed__", str(unkeyed))
                target = combined.setdefault(key, {})
                for field, value in event.items():
                    if nonempty(value):
                        target[field] = value

            merged = {**old, **{field: value for field, value in profile.items()
                                if nonempty(value)}}
            merged[event_field] = sorted(
                combined.values(),
                key=lambda event: (str(event.get("date") or ""),
                                   str(event.get("gameId") or ""),
                                   str(event.get("eventId") or "")),
            )

            old_edge = old.get("edge") or {}
            new_edge = profile.get("edge") or {}
            if old_edge.get("areas"):
                if new_edge.get("areas"):
                    merged["edge"] = {
                        **old_edge, **new_edge,
                        "areas": {**old_edge["areas"], **new_edge["areas"]},
                    }
                else:
                    merged["edge"] = old_edge

            if group == "skaters":
                hands = {}
                for hand in (old.get("hands") or []) + (profile.get("hands") or []):
                    key = (hand.get("hand"), hand.get("source"), hand.get("published_at"))
                    hands[key] = hand
                merged["hands"] = list(hands.values())
                merged["documented_archetypes"] = dict(Counter(
                    event["shooterArchetype"] for event in merged[event_field]
                    if event.get("shooterArchetype") and event.get("shooterArchetypeSource")
                    and event.get("edgeArea") and event.get("edgeAreaSource")
                ))
                merged["finishing_actions"] = dict(Counter(
                    event["finishingAction"] for event in merged[event_field]
                    if event.get("finishingAction")
                ))
            else:
                merged["net_entry_concessions"] = dict(Counter(
                    event["goalieTarget"] for event in merged[event_field]
                    if event.get("goalieTarget")
                ))
            data[group][str(pid)] = merged

    return data


def write_snapshot(data, path):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(data, separators=(",", ":"), allow_nan=False),
                         encoding="utf-8")
    temporary.replace(path)


def save(ledger, roster, path, previous_data=None):
    data = build(ledger, roster)
    previous = previous_data if previous_data is not None else load(path, data["as_of"], data["date"])
    if previous and (previous.get("date", data["date"]) > data["date"]
                     or stamp(previous.get("as_of", data["as_of"])) > stamp(data["as_of"])):
        previous = {}
    data = merge(previous, data)
    write_snapshot(data, path)
    return {
        "skaters": len(data["skaters"]),
        "goalies": len(data["goalies"]),
        "documented_archetype_players": sum(
            bool(profile.get("documented_archetypes")) for profile in data["skaters"].values()
        ),
        "handedness_players": sum(bool(profile.get("hands")) for profile in data["skaters"].values()),
        "scorer_goal_events": sum(len(profile.get("goals", [])) for profile in data["skaters"].values()),
        "goalie_concession_events": sum(
            len(profile.get("concessions", [])) for profile in data["goalies"].values()
        ),
    }


def load(path, as_of, day):
    """Read only a profile snapshot available by the requested slate/time."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        if data["date"] > day or stamp(data["as_of"]) > stamp(as_of):
            return {}
        return data
    except (OSError, ValueError, KeyError, TypeError):
        return {}
