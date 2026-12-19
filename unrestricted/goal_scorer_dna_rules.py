"""Independent experimental selector. No network, dashboard, odds or outcome input."""
from collections import defaultdict

# Extend one pair, never stack attributes from different historical goals.
AXES = ("archetype", "hand", "action", "release_zone", "strength",
        "goalie_target", "opportunity", "defensive_breakdown")
MIN_EVIDENCE = 5

def aligned_depth(own, conceded, defending_team):
    n = 0
    for i, (left, right) in enumerate(zip(own[3], conceded[3])):
        if not left or left != right:
            break
        if i == 7 and conceded[2] != defending_team:
            break
        n += 1
    # Known contradictory target rejects this route; unknown target is disclosed.
    return 0 if n == 5 and own[3][5] and conceded[3][5] else n

def align(own, conceded, units, *, player, goalie, game, date, defending_team, slate_games=()):
    """Historical event tuples already checked as-of by the snapshot loader."""
    excluded = set(slate_games) | {game}
    by_signature = defaultdict(list)
    for event in conceded:
        hist_date, key, _, signature = event
        if hist_date < date and all(key) and key[0] not in excluded and key[3] == goalie and all(signature[:5]):
            by_signature[signature[:5]].append(event)
    evidence = []
    for event in own:
        hist_date, key, _, signature = event
        if not (hist_date < date and all(key) and key[0] not in excluded and key[2] == player
                and all(signature[:5])):
            continue
        access = units.get(signature[4], ())
        if not access:
            continue
        for other in by_signature.get(signature[:5], ()):
            if key == other[1]:
                continue
            depth = aligned_depth(event, other, defending_team)
            if depth < MIN_EVIDENCE:
                continue
            evidence.append({
                "depth": depth, "axes": dict(zip(AXES[:depth], signature[:depth])),
                "scorer_event": list(key), "goalie_event": list(other[1]),
                "scorer_date": hist_date, "concession_date": other[0],
                "current_units": access, "goalie_target": "verified_match" if depth >= 6 else "unknown",
                "current_opportunity": "unverified", "current_defensive_exposure": "unverified",
                "prior_opportunity_match": depth >= 7,
                "prior_defensive_breakdown_match": depth >= 8,
            })
    return sorted(evidence, key=lambda r: (-r["depth"], r["scorer_event"], r["goalie_event"]))

def resolve(game_ids, evidence, native):
    decisions, trail = {}, {}
    for game in sorted(game_ids):
        graded = {p: routes[0]["depth"] for p, routes in evidence.get(game, {}).items() if routes}
        deepest = max(graded.values(), default=0)
        leaders = sorted(p for p, depth in graded.items() if depth == deepest)
        # No tie-break or event count. DNA can independently nominate or replace.
        chosen = leaders[0] if len(leaders) == 1 else native.get(game)
        if chosen:
            decisions[game] = chosen
        trail[game] = {"native": native.get(game), "dna": chosen,
                       "reason": "unique_goalie_specific_dna" if len(leaders) == 1
                       else "dna_tie_native_fallback" if leaders else "no_qualifying_dna_native_fallback",
                       "qualifying_candidates": graded, "dna_leaders": leaders}
    return decisions, trail

def assemble(decisions, core_size_allowed):
    result = sorted(decisions.items())
    if not core_size_allowed(len(result)) or len({p for _, p in result}) != len(result):
        return []
    return result
