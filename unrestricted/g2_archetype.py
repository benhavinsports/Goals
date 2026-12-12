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

def classify(goals, selected_lane, edge_profile=None, research_receipt=None,
             permanent_profile=None, scouting_profile=None):
    selected_lane = normalize_lane(selected_lane)
    permanent_profile = permanent_profile or {}
    scouting_profile = scouting_profile or {}

    # Consume the saved shooter ledger before requesting another game-log or
    # recap pass. Current-run PBP rows override older profile copies by event ID.
    profile_events = []
    seen = {}
    for event in list(permanent_profile.get("goal_events", [])) + list(scouting_profile.get("goals", [])):
        key = (str(event.get("gameId", "")), str(event.get("eventId", "")))
        if all(key) and event.get("source") and event.get("published_at"):
            seen[key] = dict(event)
    for event in goals:
        key = (str(event.get("gameId", "")), str(event.get("eventId", "")))
        if all(key):
            seen[key] = dict(event)
    profile_events = list(seen.values())
    goals = profile_events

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
    edge = edge_profile or scouting_profile.get("edge") or permanent_profile.get("scouting_edge_profile") or {}
    areas = edge.get("areas") if isinstance(edge.get("areas"),dict) else {}
    selected = areas.get(selected_lane) if selected_lane else None
    permanent_actions = permanent_profile.get("observed_finishing_actions") or {}
    scouting_actions = scouting_profile.get("finishing_actions") or {}
    for action, count in permanent_actions.items():
        if action and count:
            actions[str(action)] = max(actions[str(action)], int(count))
    for action, count in scouting_actions.items():
        if action and count:
            actions[str(action)] = max(actions[str(action)], int(count))
    documented_labels = sorted(set(
        permanent_profile.get("documented_archetype_labels", [])
    ) | set((scouting_profile.get("documented_archetypes") or {}).keys()))
    if isinstance(selected,dict) and type(selected.get("goals")) is int:
        own_goals = selected["goals"]
        aligned = {"OBSERVED_OWN_GOAL_ORIGIN": [{
            "lane": selected_lane,
            "goals": own_goals,
            "sog_context_only": selected.get("sog"),
            "source": selected.get("source") or edge.get("source"),
        }]} if own_goals > 0 else {}
        decision = "PASS" if own_goals > 0 else "ELIMINATED"
        basis = "saved NHL EDGE skater goal-origin profile matched to G0 lane; permanent shooter profile consumed before repeat research"
    else:
        aligned = legacy_aligned
        receipt = research_receipt or {}
        complete_zero_goal_history = (not goals and receipt.get("collection_complete") is True
                                      and not receipt.get("expected_goal_games"))
        if aligned:
            decision, basis = "PASS", "saved credited-goal profile contains a source-backed exact G0-lane annotation"
        elif complete_zero_goal_history:
            decision, basis = "ELIMINATED", "complete official game-log and scouting ledger contain no credited goal events to establish a shooter archetype"
        else:
            decision, basis = "RESEARCH_REQUIRED", "saved shooter profile consumed; exact NHL EDGE G0-lane evidence still unavailable"
        own_goals = len({r["goal_id"] for rows in aligned.values() for r in rows}) if aligned else None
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
        "permanent_profile_consumed": bool(permanent_profile),
        "permanent_profile_origin": permanent_profile.get("profile_origin", "PERMANENT_PLAYER_LEDGER" if permanent_profile else None),
        "permanent_derived_scoring_archetype": permanent_profile.get("derived_scoring_archetype"),
        "documented_archetype_labels": documented_labels,
        "profile_observed_finishing_actions": dict(actions),
        "profile_goal_event_count": len(profile_events),
        "scouting_profile_reused": bool(scouting_profile),
        "scouting_profile_edge_available": bool((scouting_profile.get("edge") or {}).get("areas")),
    }

def evaluate_population(eligible, goals, lane, edge_profiles=None, research_receipts=None,
                        permanent_profiles=None, scouting_profiles=None):
    by_player = defaultdict(list)
    for e in goals:
        by_player[str(e.get("shooterId"))].append(e)
    edge_profiles = edge_profiles or {}
    research_receipts = research_receipts or {}
    permanent_profiles = permanent_profiles or {}
    scouting_profiles = scouting_profiles or {}
    return {
        str(p["player_id"]): classify(
            by_player[str(p["player_id"])], lane,
            edge_profiles.get(str(p["player_id"])),
            research_receipts.get(str(p["player_id"])),
            permanent_profiles.get(str(p["player_id"]), {}),
            scouting_profiles.get(str(p["player_id"]), {}),
        )
        for p in eligible
    }
