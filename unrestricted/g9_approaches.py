"""Five frozen Gate 9 rule families. No outcomes, inherited picks or player names."""
from collections import Counter, defaultdict
from functools import lru_cache
from hashlib import sha256
from pathlib import Path
import csv

RULE_SHA = "61d4a6c5826d736972790dc68435b88582246a35bb31bc0f357cf46af6e71c4e"
LABELS = ("Defensive exposure and goalie vulnerability", "Scoring location alignment",
          "Offensive creation and chemistry", "Complete finishing geometry",
          "Scoring receiver identification")


@lru_cache(maxsize=1)
def families():
    raw = Path(__file__).with_name("g9_rules.csv").read_bytes()
    if sha256(raw).hexdigest() != RULE_SHA:
        raise ValueError("Gate 9 rule integrity mismatch")
    groups = [[] for _ in LABELS]
    for row in csv.DictReader(raw.decode().splitlines()):
        groups[int(row["group"]) - 1].append((int(row["mask"]), int(row["threshold"])))
    return tuple(map(tuple, groups))


def route_masks(player, units, lane, day, cutoff, signature, goal_id, normalize_lane, receipt):
    """The twenty saved checks, in bit order. Never pool across reference goals."""
    pid = player["player_id"]

    def valid(event):
        return (event["date"] < day and not event.get("emptyNet")
                and receipt(event, cutoff))

    for route in player["routes"]:
        if (route["creation_evidence"]["status"] != "SUPPORTED"
                or pid not in route["finishing_player_ids"]):
            continue
        unit = route["unit"]
        group = units[player["game_id"], player["team"], unit]
        strength = unit.split(":")[0]
        zone = route.get("g0_lane", lane)
        target = route["target"]

        def in_lane(e):
            return bool(zone and e.get("edgeAreaSource")
                        and normalize_lane(e.get("edgeArea")) == zone)

        for ref in route["creation_goals"]:
            if not (valid(ref) and str(ref["shooterId"]) == pid
                    and signature(ref)[0] == route["action"]):
                continue

            def supporting(key):
                return [e for e in route[key] if valid(e) and goal_id(e) != goal_id(ref)]

            def same(e, key):
                return bool(ref.get(key)) and ref[key] == e.get(key)

            defense = supporting("defense_goals")
            goalie = supporting("goalie_goals")
            first = str(ref.get("assist1PlayerId", ""))
            second = str(ref.get("assist2PlayerId", ""))
            checks = (
                str(ref.get("goalieId")) == player["goalie"],
                str(ref.get("againstTeamId")) == player["opponent"],
                first in group,
                second in group,
                any(same(e, "opportunityOrigin") for e in defense),
                any(same(e, "shooterArchetype") for e in goalie),
                any(in_lane(e) and signature(e)[1] == target
                    and e.get("strength") == strength for e in defense),
                first in group and any(str(e.get("assist1PlayerId")) == first
                    and str(e["shooterId"]) != pid and e.get("strength") == strength
                    for e in defense),
                bool(route.get("receiver_tendency")),
                in_lane(ref),
                signature(ref)[1] == target,
                any(in_lane(e) for e in goalie),
                any(in_lane(e) for e in defense),
                any(e.get("strength") == strength for e in goalie),
                any(in_lane(e) and e.get("strength") == strength for e in goalie),
                any(same(e, "opportunityOrigin") for e in goalie),
                any(same(e, "shooterArchetype") for e in defense),
                any(same(e, "edgeArea") for e in goalie),
                any(same(e, "edgeArea") for e in defense),
                ref.get("strength") == strength,
            )
            yield sum(1 << i for i, value in enumerate(checks) if value), strength


def unique_leader(counts):
    """Apply one rule at both levels. Never use ordering to break a tie."""
    leaders = counts.most_common(2)
    if not leaders or (len(leaders) == 2 and leaders[0][1] == leaders[1][1]):
        return ()
    return leaders[0][0]


def tally(pool, groups):
    """Count complete three-game cards. Each family gets at most one vote."""
    votes = Counter()
    reports = []
    for label, rules in zip(LABELS, groups):
        cards = Counter()
        support = Counter()
        for mask, threshold in rules:
            picks = []
            for game, members in pool.items():
                hits = []
                for pid, (masks, dual) in members.items():
                    if any((mask & bits).bit_count() >= threshold for bits in masks):
                        hits.append(pid)
                if len(hits) > 1:
                    hits = [pid for pid in hits if members[pid][1]]
                if len(hits) == 1:
                    picks.append((game, hits[0]))
                    support[picks[-1]] += 1
            if len(picks) == 3 and len({pid for _, pid in picks}) == 3:
                cards[tuple(sorted(picks))] += 1
        leaders = cards.most_common(2)
        winner = unique_leader(cards)
        if winner:
            votes[winner] += 1
        reports.append(dict(approach=label, rules=len(rules), complete=sum(cards.values()),
                            leaders=leaders, vote=winner,
                            unique_counts=[[g, p, support[g, p]] for g in pool for p in pool[g]]))
    return dict(groups=reports, approved=unique_leader(votes),
                vote_counts=votes.most_common(), decision_policy="unique_full_card_leader")


def evaluate(players, roster, targets, day, cutoff, **helpers):
    groups = families()
    units = defaultdict(set)
    for row in roster:
        for unit in row.get("projected_units") or []:
            units[row["game_id"], row["team"], unit].add(row["player_id"])
    lanes = {r["game_id"]: r.get("target_shot_origin_zone") for r in targets if "game_id" in r}
    pool = defaultdict(dict)
    # Primary assister + goalie strength, secondary assister + defense
    # archetype, or primary assister + defense area on the same route.
    pairs = (4 | 8192, 8 | 65536, 4 | 262144)

    @lru_cache(None)
    def supported(bits):
        return any((bits & mask).bit_count() >= threshold
                   for group in groups for mask, threshold in group)

    for player in players:
        game, pid = player["game_id"], player["player_id"]
        routes = set(route_masks(player, units, lanes.get(game), day, cutoff, **helpers))
        good = [(b, st) for b, st in routes if any(b & pair == pair for pair in pairs)]
        # A supported EV finish and PP finish may come from different
        # rules. Consult this only for multiple qualifiers in one game.
        strengths = {st for b, st in good if b & 524288 and supported(b)}
        pool[game][pid] = ({b for b, _ in good}, {"EV", "PP"} <= strengths)
    result = tally(pool, groups)
    result.update(rule_sha256=RULE_SHA, implementation_sha256=sha256(Path(__file__).read_bytes()).hexdigest(),
                  evaluated=len(players), method="five_groups_dual_strength_v1",
                  dual_strength=[[game, pid] for game, members in pool.items()
                                 for pid, (_, both) in members.items() if both])
    return result
