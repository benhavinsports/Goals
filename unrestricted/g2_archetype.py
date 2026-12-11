"""G2: independent, evidence-tagged scoring styles, then selected-lane fit.

Do not infer a natural archetype from a shot label, a coordinate alone,
a deployment assignment, or a player's name. A goal-mouth target is not a lane.
"""
from collections import defaultdict
try:
    from .permanent_gate_evidence import normalize_lane
except ImportError:
    from permanent_gate_evidence import normalize_lane

def classify(goals, selected_lane):
    selected_lane = normalize_lane(selected_lane)
    profiles = defaultdict(list)
    unclassified = []
    for event in goals:
        key = (str(event.get("gameId","")),str(event.get("eventId","")))
        if not all(key) or not event.get("source"):
            continue
        style = event.get("shooterArchetype")
        lane = normalize_lane(event.get("edgeArea")) if event.get("edgeAreaSource") else None
        lane_source = event.get("edgeAreaSource")
        approximate = False
        if not lane and event.get("providerOriginSource"):
            lane = normalize_lane(event.get("providerOriginZone"))
            lane_source = event["providerOriginSource"]
            approximate = bool(lane)
        if not style or not event.get("shooterArchetypeSource"):
            unclassified.append(key)
            continue
        profiles[style].append({"goal_id":key,"lane":lane,
                                "style_source":event["shooterArchetypeSource"],
                                "lane_source":lane_source,"lane_approximate":approximate})
    # A repeatable style requires corroboration, not merely a single occurrence.
    documented = {style: rows for style, rows in profiles.items()
                  if len({r["goal_id"] for r in rows}) > 1}
    aligned = {style: rows for style, rows in documented.items()
               if selected_lane and any(r["lane"] == selected_lane for r in rows)}
    return {"profiles": dict(profiles), "documented_profiles": documented,
            "aligned_profiles": aligned, "selected_lane": selected_lane,
            "unclassified_goal_ids": unclassified,
            "decision": "PASS" if aligned else "RESEARCH_REQUIRED"}

def evaluate_population(eligible, goals, lane):
    by_player = defaultdict(list)
    for e in goals:
        by_player[str(e.get("shooterId"))].append(e)
    return {str(p["player_id"]): classify(by_player[str(p["player_id"])], lane)
            for p in eligible}
