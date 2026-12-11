"""MoneyPuck second-provider goal-event research for the Unrestricted engine.

Use only credited goals, joined to official NHL goals by unique game/scorer,
period and goalie identity. Provider rink zones are explicitly approximations,
not NHL EDGE tracking polygons and never goal-mouth entry locations.
"""
import asyncio
from collections import defaultdict
from .permanent_gate_evidence import normalize_lane
from nhl_true_blender_engine.moneypuck_shot_events import collect_moneypuck_shot_mechanisms

def join_provider_goals(capture, roster, provider, observed_at):
    ids = {str(p["player_id"]) for p in roster}
    official = defaultdict(list)
    for e in capture["historicalOfficialPbpEvents"]:
        if e.get("credited") is not True or e.get("emptyNet") is not False or not e.get("goalieId") or e["date"] >= capture["date"]:
            continue
        k = (str(e["gameId"]),str(e["shooterId"]),str(e.get("period")),str(e["goalieId"]))
        if k[1] in ids:
            official[k].append(e)
    matching = defaultdict(list)
    for pid, rows in provider.items():
        for e in rows:
            if e.get("type") != "goal" or not e.get("sourceUrl") or not e.get("goalieId"):
                continue
            k = (str(e["gameId"]),str(pid),str(e.get("period")),str(e["goalieId"]))
            if len(official.get(k,[])) == 1 and e.get("date") == official[k][0]["date"]:
                matching[k].append(e)
    annotations = {(str(e["gameId"]),str(e["eventId"])):e for e in capture["historical_goal_annotations"]}
    matched = 0
    players = set()
    conflicts = []
    for k, rows in matching.items():
        if len(rows) != 1:
            continue
        raw, mp = official[k][0], rows[0]
        # Keep detailed side-specific zone when the provider also reports generic Point.
        zones = {normalize_lane(z) for z in mp.get("originZones",[]) if normalize_lane(z)}
        if len(zones)>1:
            zones.discard("point")
        if len(zones)!=1:
            continue
        zone = next(iter(zones))
        event_key = str(raw["gameId"]),str(raw["eventId"])
        annotation = annotations.get(event_key)
        if annotation is None:
            annotation = {f:raw[f] for f in ("gameId","eventId","date","shooterId","goalieId")}
            annotation.update(source=mp["sourceUrl"],published_at=observed_at)
            annotations[event_key] = annotation
        if annotation.get("edgeArea") and normalize_lane(annotation["edgeArea"]) != zone:
            conflicts.append({"goal_id":event_key,"recap":annotation["edgeArea"],"moneypuck":zone})
        annotation["providerOriginZone"] = zone
        annotation["providerOriginSource"] = mp["sourceUrl"]
        annotation["providerOriginRecordId"] = mp.get("sourceRecordId")
        annotation["providerOriginApproximate"] = True
        # Do not replace a sourced exact lane or create an archetype from a shot type.
        annotation["published_at"] = max(annotation["published_at"],observed_at)
        matched += 1
        players.add(k[1])
    capture["historical_goal_annotations"] = list(annotations.values())
    return {"matched_goals":matched,"players_with_independent_goal_locations":sorted(players),"lane_conflicts":conflicts}

def collect_and_join(capture, roster, observed_at):
    # Group independently dated official games by season; provider short IDs
    # cannot be joined across seasons without the official schedule.
    ids = {str(p["player_id"]) for p in roster}
    seasons = defaultdict(dict)
    for e in capture["historicalOfficialPbpEvents"]:
        if str(e["shooterId"]) in ids and e["date"] < capture["date"]:
            seasons[str(e["gameId"])[:4]][str(e["gameId"])] = e["date"]
    combined = defaultdict(list)
    coverage = []
    for year, dates in sorted(seasons.items()):
        day = capture["date"] if capture["date"][:4] == year else f"{int(year)+1}-06-30"
        # December through June belongs to the season starting in year.
        # The adapter's input date also applies the no-future-event filter.
        if str(int(capture["date"][:4]) - (int(capture["date"][5:7]) < 7)) == year:
            day = capture["date"]
        normalized, receipt = asyncio.run(collect_moneypuck_shot_mechanisms(day,dates,set(dates),ids))
        for pid, rows in normalized.items():
            combined[pid].extend(rows)
        coverage.append(receipt)
    return {"provider_receipts":coverage,**join_provider_goals(capture,roster,combined,observed_at())}
