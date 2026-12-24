"""Five frozen Gate 9 rule families. No outcomes, inherited picks or player names."""
from collections import Counter, defaultdict
from functools import lru_cache
from hashlib import sha256
from pathlib import Path
import csv
from itertools import combinations, product
from math import lcm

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


def ledger_event(event, history, used):
    """Fill absent fields only from the dated DNA history of this exact goal."""
    from .goal_scorer_dna import idkey, conflict_fields, dims, norm
    key = idkey(event)
    record = history.get(key)
    if not record or record[0] != event.get("date"):
        return event
    banned = conflict_fields(event)
    extra = {}
    for field, value in zip(dims, record[1]):
        if field in banned or not value or field == "shooterHandedness":
            continue
        if field == "edgeArea" and not event.get("edgeAreaSource"):
            if not event.get(field) or norm(event[field]) == value:
                extra["edgeAreaSource"] = "Master Ledger verified goal event"
            else:
                continue
        if not event.get(field):
            extra[field] = value.upper() if field == "strength" else value
    if extra:
        used.add((key, tuple(sorted(extra))))
        return {**event, **extra}
    return event


def route_masks(player, units, lane, day, cutoff, signature, goal_id, normalize_lane, receipt, dna=(), linked=None, history=None, used=None):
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
            if history and valid(ref):
                ref = ledger_event(ref, history, used)
            if not (valid(ref) and str(ref["shooterId"]) == pid
                    and signature(ref)[0] == route["action"]):
                continue

            def supporting(key):
                return [ledger_event(e, history, used) if history else e
                        for e in route[key] if valid(e) and goal_id(e) != goal_id(ref)]

            def same(e, key):
                return bool(ref.get(key)) and ref[key] == e.get(key)

            defense = supporting("defense_goals")
            goalie = supporting("goalie_goals")
            first = str(ref.get("assist1PlayerId", ""))
            second = str(ref.get("assist2PlayerId", ""))
            # Corroborate existing checks on this exact credited finish. DNA
            # never supplies a second vote or a prerequisite for a candidate.
            proof = []
            for item in dna:
                axes = item["axes"]
                if (item["target_goalie"] != player["goalie"]
                        or tuple(item["scorer_event"]) != tuple(str(ref.get(k)) for k in
                            ("gameId", "eventId", "shooterId", "goalieId"))
                        or item["goalie_event"][:2] == item["scorer_event"][:2]
                        or axes["action"] != route["action"]
                        or axes["strength"] != strength.lower()
                        or unit not in {u["unit"] for u in item["current_units"]}
                        or not zone or normalize_lane(axes["release_zone"]) != normalize_lane(zone)
                        or (axes.get("goalie_target") and axes["goalie_target"] != target)):
                    continue
                proof.append(axes)
                if linked is not None:
                    linked.append(dict(game=player["game_id"], player=pid, unit=unit,
                                       scorer=item["scorer_event"], concession=item["goalie_event"],
                                       axes=axes))
            checks = (
                str(ref.get("goalieId")) == player["goalie"],
                str(ref.get("againstTeamId")) == player["opponent"],
                first in group,
                second in group,
                any(same(e, "opportunityOrigin") for e in defense),
                bool(proof) or any(same(e, "shooterArchetype") for e in goalie),
                any(in_lane(e) and signature(e)[1] == target
                    and e.get("strength") == strength for e in defense),
                first in group and any(str(e.get("assist1PlayerId")) == first
                    and str(e["shooterId"]) != pid and e.get("strength") == strength
                    for e in defense),
                bool(route.get("receiver_tendency")),
                bool(proof) or in_lane(ref),
                any(a.get("goalie_target") == target for a in proof) or signature(ref)[1] == target,
                bool(proof) or any(in_lane(e) for e in goalie),
                any(in_lane(e) for e in defense),
                bool(proof) or any(e.get("strength") == strength for e in goalie),
                bool(proof) or any(in_lane(e) and e.get("strength") == strength for e in goalie),
                any(a.get("opportunity") for a in proof) or any(same(e, "opportunityOrigin") for e in goalie),
                any(same(e, "shooterArchetype") for e in defense),
                bool(proof) or any(same(e, "edgeArea") for e in goalie),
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


def complete_support(matches, card_size):
    """Intersect rule memberships. A card must qualify under one and the same rule."""
    cards = Counter()
    for card in combinations(sorted(matches), card_size):
        if len({g for g, _ in card}) != card_size or len({p for _, p in card}) != card_size:
            continue
        bits = matches[card[0]]
        for key in card[1:]:
            bits &= matches[key]
        if bits:
            cards[card] = bits.bit_count()
    return cards


def shared_support(reports, card_size):
    """Split a rule's support equally among its qualifiers in each game.

    Player memberships are rule bitsets. Count intersections at each multiplicity
    using an exact common denominator, with no rounding or player ordering.
    """
    totals = Counter()
    scale = 1
    for report in reports:
        counts = defaultdict(Counter)
        memberships = {}
        for game, pid, encoded in report["qualifier_masks"]:
            bits = int(encoded, 16)
            memberships[game, pid] = bits
            while bits:
                bit = bits & -bits
                counts[game][bit] += 1
                bits -= bit
        buckets = defaultdict(Counter)
        for game, rules in counts.items():
            for bit, count in rules.items():
                buckets[game][count] |= bit
        denom = lcm(*(n for group in buckets.values() for n in group)) ** card_size
        common = lcm(scale, denom)
        if common != scale:
            for key in totals:
                totals[key] *= common // scale
            scale = common
        terms = {key: [(n, bits & subset) for n, subset in buckets[key[0]].items()
                       if bits & subset] for key, bits in memberships.items()}
        for card in combinations(sorted(terms), card_size):
            if len({g for g, _ in card}) != card_size or len({p for _, p in card}) != card_size:
                continue
            if card_size == 3:
                a, b, c = card
                if not memberships[a] & memberships[b] & memberships[c]:
                    continue
            for factors in product(*(terms[k] for k in card)):
                divisor, overlap = factors[0]
                for n, bits in factors[1:]:
                    divisor *= n
                    overlap &= bits
                if overlap:
                    totals[card] += overlap.bit_count() * (scale // divisor)
    return totals, scale


def tally(pool, groups, card_size=3):
    """Each family votes once. A qualifying set supports every complete subset."""
    if card_size not in (2, 3):
        raise ValueError("Only two- or three-game cards are supported")
    votes = Counter()
    reports = []
    for label, rules in zip(LABELS, groups):
        cards = Counter()
        support = Counter()
        sizes = Counter()
        matches = Counter()
        for index, (mask, threshold) in enumerate(rules):
            picks = []
            for game, members in pool.items():
                hits = []
                for pid, (masks, dual) in members.items():
                    if any((mask & bits).bit_count() >= threshold for bits in masks):
                        hits.append(pid)
                        matches[game, pid] |= 1 << index
                if len(hits) > 1:
                    hits = [pid for pid in hits if members[pid][1]]
                if len(hits) == 1:
                    picks.append((game, hits[0]))
                    support[picks[-1]] += 1
            sizes[len(picks)] += 1
            for card in combinations(sorted(picks), card_size):
                if len({pid for _, pid in card}) == card_size:
                    cards[card] += 1
        # Preserve all contestants, even when several have dual-strength support.
        # Keep decisive family evidence first. Only a family without a resolved
        # card can use its full set of supported combinations as a fallback.
        complete = complete_support(matches, card_size)
        resolved_count = sum(cards.values())
        if not cards:
            cards = complete
        leaders = cards.most_common(2)
        winner = unique_leader(cards)
        if winner:
            votes[winner] += 1
        reports.append(dict(approach=label,
                            resolved_support=resolved_count,
                            full_support=sum(complete.values()),
                            distinct_supported_cards=len(complete),
                            # Bit i corresponds to rule i in the frozen family.
                            qualifier_masks=[[g, p, hex(bits)] for (g, p), bits in sorted(matches.items())],
                            rules=len(rules), complete=sum(cards.values()),
                            leaders=leaders, vote=winner, qualifying_game_counts=dict(sizes),
                            unique_counts=[[g, p, support[g, p]] for g in pool for p in pool[g]]))
    approved = unique_leader(votes)
    comparison = {}
    if not approved:
        totals, scale = shared_support(reports, card_size)
        comparison = dict(denominator=scale, leaders=totals.most_common(2),
                          supported_cards=len(totals), selection=unique_leader(totals))
        approved = comparison["selection"]
    return dict(card_size=card_size, groups=reports, approved=approved, shared_support=comparison,
                vote_counts=votes.most_common(), decision_policy=("unique_shared_rule_support" if comparison else "unique_full_card_leader"))


def evaluate(players, roster, targets, day, cutoff, *, card_size=3, dna_evidence=None, dna_history=None, **helpers):
    groups = families()
    units = defaultdict(set)
    for row in roster:
        for unit in row.get("projected_units") or []:
            units[row["game_id"], row["team"], unit].add(row["player_id"])
    lanes = {r["game_id"]: r.get("target_shot_origin_zone") for r in targets if "game_id" in r}
    pool = defaultdict(dict)
    history = {key: (day_seen, axes) for rows in (dna_history or {}).values()
               for day_seen, key, _, axes in rows if day_seen < day and key[0] not in lanes}
    used = set()
    linked = []
    coverage = []
    @lru_cache(None)
    def supported(bits):
        return any((bits & mask).bit_count() >= threshold
                   for group in groups for mask, threshold in group)

    for player in players:
        game, pid = player["game_id"], player["player_id"]
        proofs = (dna_evidence or {}).get(game, {}).get(pid, ())
        routes = set(route_masks(player, units, lanes.get(game), day, cutoff,
                                 dna=proofs, linked=linked, history=history, used=used, **helpers))
        coverage.append(dict(game=game, player=pid, evidence_patterns=len(routes),
                             matched_any_rule=any(supported(b) for b, _ in routes)))
        # A supported EV finish and PP finish may come from different
        # rules. Consult this only for multiple qualifiers in one game.
        strengths = {st for b, st in routes if b & 524288 and supported(b)}
        pool[game][pid] = ({b for b, _ in routes}, {"EV", "PP"} <= strengths)
    result = tally(pool, groups, card_size)
    result.update(rule_sha256=RULE_SHA, implementation_sha256=sha256(Path(__file__).read_bytes()).hexdigest(),
                  evaluated=len(players), method="five_groups_dual_strength_v5",
                  dna_links=linked, coverage=coverage, ledger_fills=sorted(used),
                  dual_strength=[[game, pid] for game, members in pool.items()
                                 for pid, (_, both) in members.items() if both])
    return result
