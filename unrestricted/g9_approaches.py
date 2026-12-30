"""Five frozen Gate 9 rule families. No outcomes, inherited picks or player names."""
from collections import Counter, defaultdict
from functools import lru_cache
from hashlib import sha256
from pathlib import Path
import csv
from itertools import combinations, product
from math import lcm
from fractions import Fraction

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
    """Archived v5 tally; retained only to reproduce prior immutable outputs."""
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


def linked_situations(player, units, lane, day, cutoff, *, dna=(), history=None, used=None, linked=None, target_receipts=(), **helpers):
    """Attach native exact scoring-situation resolution to EACH rule reference.

    Never treat a different goal's matching release as proof of this reference.
    Missing geometry is partial evidence, not a new eligibility restriction.
    """
    from .run_g0_g10 import scorer_goal_zone_alignment
    from .goal_scorer_dna import conflict_fields
    gid, pid = player["game_id"], player["player_id"]
    id_of, norm_lane = helpers["goal_id"], helpers["normalize_lane"]
    signature, receipt = helpers["signature"], helpers["receipt"]
    # The existing season is the reference period, not a trailing streak.
    season_start = f"{int(day[:4]) - (int(day[5:7]) < 7)}-07-01"
    def eligible(e):
        return (season_start <= e.get("date", "") < day and not e.get("emptyNet")
                and receipt(e, cutoff))
    out = []
    documented = {(e["action"],e["target"]):set() for e in target_receipts}
    for e in target_receipts:
        documented[e["action"],e["target"]].add(tuple(map(str,e["event"][:2])))
    for original in player["routes"]:
        route = {**original}
        # Keep source dates and all G8 identities immutable; previous season
        # history stays in the archived route, not in the current G9 ballots.
        for field in ("scorer_goals", "goalie_goals", "defense_goals", "creation_goals"):
            route[field] = [e for e in original.get(field, []) if eligible(e)]
        if not route["creation_goals"]:
            continue
        # An alternate goalie weakness cannot masquerade as the selected G0
        # finishing route. Retain its raw reference in G9 as contextual.
        g0_match = not documented or (route["action"],route["target"]) in documented
        if documented and g0_match:
            ids = documented[route["action"],route["target"]]
            route["goalie_goals"] = [e for e in route["goalie_goals"] if tuple(map(str,id_of(e))) in ids]
        creation = route.get("creation_evidence") or {}
        creation_ids = {tuple(map(str, x)) for x in creation.get("goal_event_ids", [])}
        zone = norm_lane(route.get("g0_lane") or lane)
        # Explicit sourced G0-lane conflicts cannot be overridden with an
        # approximate coordinate. Preserve the native matching taxonomy.
        disallowed = {tuple(map(str, id_of(e))) for e in route["scorer_goals"] + route["goalie_goals"]
            if conflict_fields(e).intersection({"edgeArea", "finishingAction", "goalieTarget"})
            or (zone and e.get("edgeAreaSource") and norm_lane(e.get("edgeArea"))
                and norm_lane(e.get("edgeArea")) != zone)}
        alignment = scorer_goal_zone_alignment(route)
        pairs = defaultdict(list)
        if creation.get("status") == "SUPPORTED" and all(route.get("facts", {}).get(k) for k in
                ("shooting_orientation", "deployment", "defense", "puck_creation")):
            for pair in alignment["matched_zone_receipts"]:
                if pair["basis"] != "tracked_event" or norm_lane(pair["zone"]) != zone:
                    continue
                concessions = {tuple(map(str, x)) for x in pair["concession_events"]} - disallowed
                own = {tuple(map(str, x)) for x in pair["scorer_events"]} & creation_ids - disallowed
                for rid in own:
                    if concessions:
                        pairs[rid].append({**pair, "scorer_events":[list(rid)],
                                          "concession_events":[list(x) for x in sorted(concessions)]})
        for ref in route["creation_goals"]:
            rid = tuple(map(str, id_of(ref)))
            ref_target = signature(ref)[1]
            ref_lane = norm_lane(ref.get("edgeArea")) if ref.get("edgeAreaSource") else None
            contradicted = (not g0_match or (bool(ref_target) and ref_target != route["target"])
                            or (bool(zone) and bool(ref_lane) and ref_lane != zone))
            one = {**player, "routes": [{**route, "creation_goals": [ref]}]}
            for bits, strength in route_masks(one, units, lane, day, cutoff,
                    dna=dna, linked=linked, history=history, used=used, **helpers):
                out.append(dict(bits=bits, strength=strength, goal_ref=list(rid),
                    unit=route["unit"], action=route["action"], net_entry=route["target"],
                    ballot_eligible=not contradicted,
                    own_lane=ref_lane, own_target=ref_target or None,
                    g0_goalie_route_match=g0_match,
                    linked_receipts=pairs.get(rid, []) if not contradicted else []))
    # No occurrence-count weighting: exact and partial rule membership is boolean.
    return out


def integrated_tally(pool, groups, card_size=3):
    """Existing five families + linked scoring-situation resolution, per game.

    One rule qualifies on one reference. Prefer that rule's complete native
    scoring-situation links when present; otherwise retain all partial
    qualifiers. Each rule divides one vote among its qualifiers. All five
    family shares are normalized by family size, as in the frozen linked
    research. Neither EV+PP nor a shared rule across different games is needed.
    """
    if card_size not in (2, 3):
        raise ValueError("Only two- or three-game cards are supported")
    reports = [dict(approach=label, rules=len(rules), game_ballots=[])
               for label,rules in zip(LABELS, groups)]
    decisions = []
    all_scores = {}
    for game, candidates in sorted(pool.items()):
        ids = sorted(candidates)
        support = {pid: [Fraction(0) for _ in groups] for pid in ids}
        linked_support = {pid: [Fraction(0) for _ in groups] for pid in ids}
        family_votes = {pid: [0 for _ in groups] for pid in ids}
        for fi, rules in enumerate(groups):
            # Deduplicate route evidence before applying the immutable rules.
            masks = {pid:{row["bits"] for row in candidates[pid] if row.get("ballot_eligible",True)} for pid in ids}
            exact = {pid:{row["bits"] for row in candidates[pid] if row.get("ballot_eligible",True) and row.get("linked_receipts")}
                     for pid in ids}
            qualified, connected = Counter(), Counter()
            raw_votes, links = Counter(), Counter()
            # Accumulate integer shares by denominator; exact fractions are
            # constructed once per unique denominator, not per rule.
            for rule, threshold in rules:
                active = [pid for pid in ids if any((b & rule).bit_count() >= threshold for b in masks[pid])]
                linked_ids = [pid for pid in active if any((b & rule).bit_count() >= threshold for b in exact[pid])]
                qualified.update(active); connected.update(linked_ids)
                chosen = linked_ids or active
                for pid in chosen:
                    raw_votes[pid, len(chosen)] += 1
                for pid in linked_ids:
                    links[pid, len(linked_ids)] += 1
            if rules:
                for (pid,n), count in raw_votes.items():
                    support[pid][fi] += Fraction(count,n*len(rules))
                for (pid,n), count in links.items():
                    linked_support[pid][fi] += Fraction(count,n*len(rules))
            best = max((support[pid][fi] for pid in ids), default=Fraction(0))
            leaders = [pid for pid in ids if best > 0 and support[pid][fi] == best]
            for pid in leaders: family_votes[pid][fi] = 1
            reports[fi]["game_ballots"].append(dict(game_id=game, family_leaders=leaders,
                candidates=[dict(player_id=pid, qualified_rules=qualified[pid], linked_rules=connected[pid],
                                 share=str(support[pid][fi]), linked_share=str(linked_support[pid][fi])) for pid in ids]))
        # Exact previous research tuple: number of families won, then
        # full-rule linked support, then total resolved rule support.
        rank = {pid:(sum(family_votes[pid]),sum(linked_support[pid]),sum(support[pid])) for pid in ids}
        all_scores[game] = {pid:[rank[pid][0],str(rank[pid][1]),str(rank[pid][2])] for pid in ids}
        best = max(rank.values(), default=(0,Fraction(0),Fraction(0)))
        leaders = [pid for pid in ids if rank[pid] == best and any(best)]
        decisions.append(dict(game_id=game, candidates=ids, leaders=leaders,
                              rank=[best[0],str(best[1]),str(best[2])]))
    # Preserve the five individually frozen comparison cards for the
    # existing prospective audit. They are never a replacement Core.
    for report in reports:
        candidates=[]
        for row in report["game_ballots"]:
            if len(row["family_leaders"]) != 1: continue
            pid=row["family_leaders"][0]
            share=next(Fraction(p["share"]) for p in row["candidates"] if p["player_id"]==pid)
            candidates.append((row["game_id"],pid,share))
        candidates.sort(key=lambda e:e[2],reverse=True)
        report["vote"]=()
        if len(candidates)>=card_size and (len(candidates)==card_size or candidates[card_size-1][2]!=candidates[card_size][2]):
            proposal=tuple((g,p) for g,p,_ in candidates[:card_size])
            if len({p for _,p in proposal})==card_size:
                report["vote"]=proposal
    game_winners = []
    for d in decisions:
        if len(d["leaders"]) == 1:
            p=d["leaders"][0]
            game_winners.append((d["game_id"],p,(d["rank"][0],Fraction(d["rank"][1]),Fraction(d["rank"][2]))))
    game_winners.sort(key=lambda e:e[2],reverse=True)
    approved = ()
    if len(game_winners) >= card_size and (len(game_winners)==card_size or game_winners[card_size-1][2] != game_winners[card_size][2]):
        proposed=tuple((gid,pid) for gid,pid,_ in game_winners[:card_size])
        if len({pid for _,pid in proposed})==card_size:
            approved=proposed
    return dict(card_size=card_size, groups=reports, approved=approved,
                matchup_decisions=decisions, candidate_scores=all_scores,
                decision_policy="five_families_linked_scoring_situations_per_game")


def evaluate(players, roster, targets, day, cutoff, *, card_size=3, dna_evidence=None, dna_history=None, **helpers):
    groups = families()
    units = defaultdict(set)
    for row in roster:
        for unit in row.get("projected_units") or []:
            units[row["game_id"], row["team"], unit].add(row["player_id"])
    lanes = {r["game_id"]: r.get("target_shot_origin_zone") for r in targets if "game_id" in r}
    history = {key: (day_seen, axes) for rows in (dna_history or {}).values()
               for day_seen, key, _, axes in rows if day_seen < day and key[0] not in lanes}
    used = set()
    linked = []
    coverage = []
    pool = defaultdict(dict)
    target_refs = {r["game_id"]:(r.get("selected_edge_evidence") or {}).get("ledger_dna_concessions",[]) for r in targets if "game_id" in r}
    @lru_cache(None)
    def supported(bits):
        return any((bits & mask).bit_count() >= threshold
                   for group in groups for mask, threshold in group)
    for player in players:
        game, pid = player["game_id"], player["player_id"]
        proofs = (dna_evidence or {}).get(game, {}).get(pid, ())
        rows = linked_situations(player, units, lanes.get(game), day, cutoff,
                                dna=proofs, history=history, used=used, linked=linked, target_receipts=target_refs.get(game,[]), **helpers)
        pool[game][pid] = rows
        coverage.append(dict(game=game, player=pid, evidence_patterns=len({(r["bits"],r["strength"]) for r in rows}),
                             matched_any_rule=any(r.get("ballot_eligible",True) and supported(r["bits"]) for r in rows),
                             linked_reference_count=len({tuple(r["goal_ref"]) for r in rows if r.get("linked_receipts")})))
    result = integrated_tally(pool, groups, card_size)
    result.update(rule_sha256=RULE_SHA, implementation_sha256=sha256(Path(__file__).read_bytes()).hexdigest(),
                  evaluated=len(players), method="five_families_linked_same_event_v1",
                  dna_links=linked, coverage=coverage, ledger_fills=sorted(used),
                  scoring_situations=[dict(game=game,player=pid,references=rows)
                    for game,players in sorted(pool.items()) for pid,rows in sorted(players.items())])
    return result
