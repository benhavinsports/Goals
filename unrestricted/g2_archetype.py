"""G2: independent shooter scoring archetype matched to the G0 weakness lane.

Primary evidence is each skater's own NHL EDGE credited goals by rink-origin
area. Recap labels are optional corroboration, never a required input. No
same-goalie head-to-head requirement and no shot-volume ranking.
"""
from collections import defaultdict, Counter
try:
    from .permanent_gate_evidence import normalize_lane
except ImportError:
    from permanent_gate_evidence import normalize_lane

def classify(goals, selected_lane, edge_profile=None, research_receipt=None):
    selected_lane = normalize_lane(selected_lane)
    profiles = defaultdict(list)
    unclassified = []
    actions = Counter()
    for event in goals:
        key = (str(event.get("gameId","")),str(event.get("eventId","")))
        if not all(key) or not event.get("source"):
            continue
        style = event.get("shooterArchetype")
        lane = normalize_lane(event.get("edgeArea")) if event.get("edgeAreaSource") else None
        lane_source = event.get("edgeAreaSource")
        if not style or not event.get("shooterArchetypeSource"):
            unclassified.append(key)
        else:
            profiles[style].append({"goal_id":key,"lane":lane,
                                    "style_source":event["shooterArchetypeSource"],
                                    "lane_source":lane_source})
        action = event.get("finishingAction") or {
            "wrist":"wrist","snap":"snap","slap":"slap",
            "backhand":"backhand","tip-in":"deflection","deflected":"deflection",
        }.get(str(event.get("officialShotType") or "").lower())
        if action:
            actions[str(action)] += 1
    documented = {style: rows for style, rows in profiles.items()
                  if len({r["goal_id"] for r in rows}) > 1}
    legacy_aligned = {style: rows for style, rows in documented.items()
                      if selected_lane and any(r["lane"] == selected_lane for r in rows)}
    edge = edge_profile or {}
    areas = edge.get("areas") if isinstance(edge.get("areas"),dict) else {}
    selected = areas.get(selected_lane) if selected_lane else None
    if isinstance(selected,dict) and type(selected.get("goals")) is int:
        own_goals = selected["goals"]
        aligned = {"OBSERVED_OWN_GOAL_ORIGIN": [{
            "lane": selected_lane,
            "goals": own_goals,
            "sog_context_only": selected.get("sog"),
            "source": selected.get("source") or edge.get("source"),
        }]} if own_goals > 0 else {}
        decision = "PASS" if own_goals > 0 else "ELIMINATED"
        basis = "NHL_EDGE skater's own credited goals from G0-selected rink-origin area"
    else:
        aligned = legacy_aligned
        receipt = research_receipt or {}
        complete_zero_goal_history = (not goals and receipt.get("collection_complete") is True
                                      and not receipt.get("expected_goal_games"))
        if aligned:
            decision, basis = "PASS", "sourced repeatable recap archetype and lane annotation"
        elif complete_zero_goal_history:
            decision, basis = "ELIMINATED", "complete official game-log and scouting ledger contain no credited goal events to establish a shooter archetype"
        else:
            decision, basis = "RESEARCH_REQUIRED", "skater EDGE lane evidence unavailable"
        own_goals = None
    return {
        "profiles": dict(profiles),
        "documented_profiles": documented,
        "aligned_profiles": aligned,
        "selected_lane": selected_lane,
        "own_goal_origin_count": own_goals,
        "own_goal_origin_profile": edge,
        "observed_finishing_actions": dict(actions),
        "unclassified_goal_ids": unclassified,
        "decision": decision,
        "decision_basis": basis,
        "research_receipt": research_receipt or {},
    }

def evaluate_population(eligible, goals, lane, edge_profiles=None, research_receipts=None):
    by_player = defaultdict(list)
    for e in goals:
        by_player[str(e.get("shooterId"))].append(e)
    edge_profiles = edge_profiles or {}
    research_receipts = research_receipts or {}
    return {
        str(p["player_id"]): classify(
            by_player[str(p["player_id"])], lane,
            edge_profiles.get(str(p["player_id"])),
            research_receipts.get(str(p["player_id"]))
        )
        for p in eligible
    }
