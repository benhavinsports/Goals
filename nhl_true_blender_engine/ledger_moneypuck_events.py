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


def publish_scouting_archetypes(snapshot, scouting):
    """Put the already verified card labels in Blender’s existing G2 input.

    No scoring/selection logic is run here. Use the public Ledger build time
    (not game date or archive timestamp) for newly available evidence.
    """
    from datetime import datetime
    from urllib.parse import urlsplit

    def stamp(value):
        t = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if t.tzinfo is None:
            raise ValueError("Expected dated Ledger evidence with an offset")
        return t

    published = snapshot["generated_at"]
    now = stamp(published)
    if scouting.get("schema_version") != 1 or stamp(scouting["as_of"]) > now:
        raise ValueError("Expected the existing published scouting ledger, no newer than the card build")
    groups = scouting["skaters"], scouting["goalies"]
    views = "goals", "concessions"
    keys = ("gameId", "eventId", "shooterId", "goalieId", "date")
    index = {}
    for role, field in zip(groups, views):
        for p in role.values():
            for row in p.get(field, []):
                k = (field, str(row.get("gameId")), str(row.get("eventId")))
                index.setdefault(k, []).append(row)
    corrected_goal = ('2026020509', '76', '8482874', '8480313', '2026-12-10')
    stale_scorer = '8483570'  # Ben Meyers assisted on the credited Melanson goal.
    def identity(event):
        return tuple(str(event.get(k) or "") for k in keys)

    # These are annotations already resolved by the official-card audit, not
    # new interpretations of captions, shots, or unverified provider metadata.
    # Require the goalie card to independently mirror the exact official goal.
    official_goalie_rows = {
        (identity(row), row.get("shooterArchetype"), row.get("shooterArchetypeSource"),
         row.get("source"))
        for pid, card in snapshot["goalies"].items()
        for row in card.get("official_goal_events", [])
        if str(row.get("goalieId")) == str(pid) and row.get("emptyNet") is False
    }
    official_tags = {"rebound_finisher", "net_front_redirector", "interior_receiver",
                     "puck_carrying_middle_lane_finisher", "point_shooter_through_traffic"}
    disputed = official_disputed_fields(snapshot, keys)
    count = hold_disputed_scouting_fields(scouting, keys, disputed)
    for card in snapshot["skaters"].values():
        for e in card.get("official_goal_events", []):
            obs = e.get("moneyPuckGoalEvidence") or {}
            tag = e.get("shooterArchetype")
            source = e.get("shooterArchetypeSource") or ""
            if (e.get("emptyNet") is not False or not all(e.get(k) for k in keys)
                    or e.get("source") != f"https://api-web.nhle.com/v1/gamecenter/{e['gameId']}/play-by-play"):
                continue
            open_fields = disputed.get(identity(e), set())
            if "shooterArchetype" in open_fields:
                continue
            if source == SOURCE:
                if obs.get("source") != SOURCE or not obs.get("archetypeBasis") or _archetype(obs, e) != tag:
                    continue
            else:
                url = urlsplit(source)
                if (tag not in official_tags or url.scheme != "https"
                        or url.netloc not in {"www.nhl.com", "nhl.com"}
                        or not url.path.startswith(("/video/", "/news/"))
                        or (identity(e), tag, source, e["source"]) not in official_goalie_rows):
                    continue
            matched = [index.get((f, str(e["gameId"]), str(e["eventId"])), []) for f in views]
            corrected = (tuple(str(e[k]) for k in keys) == corrected_goal
                         and (e.get("period"), e.get("timeInPeriod")) == (1, "02:17")
                         and stale_scorer in {str(p) for p in e.get("assistIds", [])})
            stale = []
            if corrected:
                # Certify each stale mirror's full event identity before removing
                # it. An unknown conflict or duplicate still fails closed.
                old = corrected_goal[:2] + (stale_scorer,) + corrected_goal[3:]
                for role, field, rs, owner in zip(groups, views, matched,
                                                   (stale_scorer, corrected_goal[3])):
                    rows = role.get(owner, {}).get(field, [])
                    if len(rs) == 1 and tuple(str(rs[0].get(k)) for k in keys) == old:
                        if any(r is rs[0] for r in rows):
                            stale.append((rows, rs[0]))
            ignored = {id(row) for _, row in stale}
            remaining = [[row for row in rs if id(row) not in ignored] for rs in matched]
            if any(len(rs) > 1 or any(
                    any(str(row.get(k)) != str(e[k]) for k in keys)
                    or (row.get("shooterArchetype") and row["shooterArchetype"] != tag)
                    for row in rs) for rs in remaining):
                continue
            for rows, row in stale:
                rows[:] = [r for r in rows if r is not row]
            changed = bool(stale)
            for role, field, rs, pid in zip(groups, views, remaining, (e["shooterId"], e["goalieId"])):
                if rs:
                    row = rs[0]
                    if row.get("shooterArchetype") and row.get("shooterArchetypeSource"):
                        continue
                else:
                    entry = role.setdefault(str(pid), {field: []})
                    row = {k: e[k] for k in keys}
                    row.update(source=e["source"], emptyNet=False)
                    # Carry through only the separately sourced exact origin, if
                    # present. MoneyPuck release coordinates are not an EDGE lane.
                    if not corrected and "edgeArea" not in open_fields and e.get("edgeArea") and e.get("edgeAreaSource"):
                        row.update(edgeArea=e["edgeArea"], edgeAreaSource=e["edgeAreaSource"])
                    if corrected:
                        # Use the current official card's verified finish and
                        # side, not locations or identity from the old row.
                        for value, source in (("finishingAction", "ledgerFinishSource"),
                                              ("goalieTarget", "ledgerTargetSource")):
                            if value not in open_fields and e.get(value) and e.get(source):
                                row[value] = e[value]
                                row["annotation_source"] = e[source]
                    if e.get("officialShotType"):
                        row["officialShotType"] = e["officialShotType"]
                    entry.setdefault(field, []).append(row)
                # Existing earlier evidence keeps its archived original. The
                # supplemented row is eligible only after this publication.
                row.update(shooterArchetype=tag, shooterArchetypeSource=source,
                           published_at=published)
                changed = True
            count += changed
    count += publish_existing_official_routes(snapshot, scouting, keys, published, disputed)
    if count:
        scouting["as_of"] = published
    return count


def publish_existing_official_routes(snapshot, scouting, keys, published, disputed):
    """Use only already documented complete routes, matched on both card views."""
    from urllib.parse import urlsplit

    fields = {"finishingAction": "ledgerFinishSource",
              "goalieTarget": "ledgerTargetSource", "edgeArea": "edgeAreaSource"}

    def event(row):
        return tuple(str(row.get(k) or "") for k in keys)

    def route(row):
        return tuple((row.get(field), row.get(source)) for field, source in fields.items())

    def official(source):
        url = urlsplit(source or "")
        parts = url.path.lstrip("/").split("/", 2)
        return (url.scheme == "https" and url.netloc in {"nhl.com", "www.nhl.com"}
                and len(parts) >= 2 and (parts[0] in {"news", "video"}
                                         or (len(parts) == 3 and parts[0].isalpha()
                                             and parts[1] == "news")))

    views = (("skaters", "goals"), ("goalies", "concessions"))
    saved = defaultdict(list)
    for role, field in views:
        for owner, card in scouting[role].items():
            for row in card.get(field, []):
                saved[role, event(row)[:2]].append((str(owner), row))
    goalie_cards = defaultdict(list)
    for owner, card in snapshot["goalies"].items():
        for row in card.get("official_goal_events", []):
            if str(row.get("goalieId")) == str(owner) and row.get("emptyNet") is False:
                goalie_cards[event(row)].append(row)

    count = 0
    for owner, card in snapshot["skaters"].items():
        for row in card.get("official_goal_events", []):
            k = event(row)
            values = route(row)
            mirrors = goalie_cards.get(k, [])
            if (not all(k) or str(owner) != k[2] or row.get("emptyNet") is not False
                    or row.get("source") != f"https://api-web.nhle.com/v1/gamecenter/{k[0]}/play-by-play"
                    or set(fields).intersection(disputed.get(k, set()))
                    or len(mirrors) != 1 or route(mirrors[0]) != values
                    or mirrors[0].get("source") != row["source"]
                    or not all(value and official(source) for value, source in values)):
                continue
            matches = [saved[role, k[:2]] for role, _ in views]
            if any(len(found) > 1 or any(
                    owner_id != pid or event(other) != k
                    or any(other.get(field) and other[field] != row[field] for field in fields)
                    for owner_id, other in found) for pid, found in zip(k[2:4], matches)):
                continue
            changed = False
            for (role, field), pid, found in zip(views, k[2:4], matches):
                if found:
                    target = found[0][1]
                else:
                    target = {name: row[name] for name in keys}
                    target.update(source=row["source"], emptyNet=False)
                    card_rows = scouting[role].setdefault(pid, {}).setdefault(field, [])
                    card_rows.append(target)
                    found.append((pid, target))
                needs = [name for name, source in fields.items()
                         if not target.get(name) or not target.get(source)]
                if needs:
                    for name in needs:
                        target.setdefault(name, row[name])
                        if not target.get(name):
                            target[name] = row[name]
                        source = fields[name]
                        if not target.get(source):
                            target[source] = row[source]
                    if not target.get("annotation_source"):
                        target["annotation_source"] = row["ledgerFinishSource"]
                    target["published_at"] = published
                    changed = True
            count += changed
    return count




def official_disputed_fields(snapshot, keys):
    """Use the same exact-event conflict register already displayed on the cards."""
    flags = defaultdict(set)
    supported = {"finishingAction", "goalieTarget", "edgeArea", "shooterArchetype"}
    for role in ("skaters", "goalies"):
        for card in snapshot[role].values():
            for e in card.get("official_goal_events", []):
                k = tuple(str(e.get(field) or "") for field in keys)
                if not all(k) or e.get("source") != f"https://api-web.nhle.com/v1/gamecenter/{k[0]}/play-by-play":
                    continue
                for flag in e.get("field_conflicts", []):
                    expected = tuple(str(flag.get(field) or "") for field in
                                     ("game_id", "event_id_number", "scorer_id", "goalie_id"))
                    if (flag.get("resolved") is False and expected == k[:4]
                            and flag.get("field") in supported):
                        flags[k].add(flag["field"])
    return flags


def hold_disputed_scouting_fields(scouting, keys, disputed):
    """Leave the verified remainder; withhold only disputed fields in this export."""
    aliases = {
        "finishingAction": ("finishingAction", "finishing_action", "ledgerFinishSource"),
        "goalieTarget": ("goalieTarget", "goalie_target", "ledgerTargetSource"),
        "edgeArea": ("edgeArea", "edge_area", "edgeAreaSource", "edge_area_source",
                     "goalZone", "goal_zone"),
        "shooterArchetype": ("shooterArchetype", "shooter_archetype",
                             "shooterArchetypeSource", "shooter_archetype_source"),
    }
    changed = set()
    for role, field in (("skaters", "goals"), ("goalies", "concessions")):
        for card in scouting[role].values():
            for row in card.get(field, []):
                k = tuple(str(row.get(name) or "") for name in keys)
                for name in disputed.get(k, ()):
                    for column in aliases[name]:
                        if column in row:
                            row.pop(column)
                            changed.add(k)
    return len(changed)
