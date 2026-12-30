"""One dated Master Ledger/DNA context for official G0–G10 execution."""
from collections import defaultdict

from .goal_scorer_dna import conflict_fields, get, norm, profiles, published_routes, route_join
from .permanent_gate_evidence import normalize_lane, target_lane


class LedgerDNAContext:
    def __init__(self, permanent, game_ids, cutoff, date):
        self.cutoff = cutoff
        self.season_start = f"{int(date[:4]) - (int(date[5:7]) < 7)}-07-01"
        self.permanent = permanent
        # Both the live collector and solver must make G0 from the same inputs.
        # Supplemental scouting collected after G0 is not a different G0 vote.
        self.history = profiles(route_join(
            (row, get(row, "againstTeamId"), conflict_fields(row))
            for row in published_routes(permanent, cutoff, date, game_ids)
        ))
        self.concessions = defaultdict(lambda: defaultdict(list))
        self.partial_concessions = defaultdict(lambda: defaultdict(list))
        self.finishes = defaultdict(lambda: defaultdict(list))
        for skater, rows in self.history[0].items():
            for day, key, _, axes in rows:
                action, lane, target = axes[2], normalize_lane(axes[3]), axes[5]
                if not (action and lane):
                    continue
                evidence = {"event": list(key), "date": day, "action": action,
                            "target": target or None}
                self.finishes[skater][lane].append(evidence)
                self.partial_concessions[key[3]][lane].append(evidence)
                if target:
                    self.concessions[key[3]][lane].append(evidence)

    def g0(self, game, zones):
        # Distinct credited finishing-action/net-entry routes, not goal totals
        # or save percentiles, identify documented vulnerability. Retain the
        # stored EDGE observations for audit, never use them to break a tie.
        _, comparison = target_lane(game, zones)
        ids = [str(game.get(k, "")) for k in ("home_goalie", "away_goalie")]
        side = {ids[0]: "away", ids[1]: "home"}
        records = {}
        for goalie in ids:
            records[goalie] = {lane: [e for e in events if e["date"] >= self.season_start]
                for lane,events in self.concessions[goalie].items()
                if lane != "behind_the_net"}
        def route_key(events):
            routes = {(e["action"],e["target"]) for e in events}
            return len(routes), len({t for _,t in routes})
        profiles = {gid:route_key([r for rows in records[gid].values() for r in rows]) for gid in ids}
        partial = {gid:{lane:[e for e in events if e["date"] >= self.season_start]
                        for lane,events in self.partial_concessions[gid].items() if lane!="behind_the_net"}
                   for gid in ids}
        # Continue an exact tie with distinct independently documented
        # action/release-lane paths (including unclassified entry side).
        # This does not infer entry targets or count event volume.
        def partial_profile(gid, lanes):
            return len({(lane,e["action"]) for lane in lanes for e in partial[gid].get(lane,[])})
        viable = all(profiles[gid][0] for gid in ids)
        by_key = {(r["goalie"],r["lane"]):r for r in comparison}
        diagnostics = []
        for gid in ids:
            for lane, events in sorted(records[gid].items()):
                if not events: continue
                original = by_key.get((gid,lane), {})
                diagnostics.append({**original,"goalie":gid,"side":side[gid],"lane":lane,
                    "ledger_dna_concessions":events,"credited_route_count":route_key(events)[0],
                    "distinct_entry_targets":route_key(events)[1],
                    "goalie_route_profile":list(profiles[gid]),
                    "partial_action_lane_paths":partial_profile(gid,[lane]),
                    "partial_action_lane_receipts":partial[gid].get(lane,[]),
                    "evidence_basis":"current_season_credited_finishing_routes"})
        # Preserve incomparable stored EDGE rows as audit context, not votes.
        documented_keys = {(r["goalie"],r["lane"]) for r in diagnostics}
        diagnostics.extend({**r,"ledger_dna_concessions":[],"credited_route_count":0,
                            "distinct_entry_targets":0,"goalie_route_profile":list(profiles[r["goalie"]]),
                            "evidence_basis":"context_only_not_a_vote"} for r in comparison
                           if (r["goalie"],r["lane"]) not in documented_keys)
        if not viable:
            return None, diagnostics, False
        best = max(profiles.values())
        leaders = [gid for gid in ids if profiles[gid] == best]
        if len(leaders) > 1:
            # Continue the same comparison at the individual documented
            # weakness area: a concentrated diverse route is different from
            # disconnected single-action areas. No raw goal or save totals.
            area_profiles = {gid:max((route_key(events) for events in records[gid].values() if events),
                                     default=(0,0)) for gid in leaders}
            best_area = max(area_profiles.values())
            leaders = [gid for gid in leaders if area_profiles[gid] == best_area]
        if len(leaders)>1:
            broader = {gid:partial_profile(gid,partial[gid]) for gid in leaders}
            best_broader=max(broader.values())
            leaders=[gid for gid in leaders if broader[gid]==best_broader]
        if len(leaders) != 1:
            return None, diagnostics, True
        gid = leaders[0]
        areas = [r for r in diagnostics if r["goalie"] == gid and r["credited_route_count"]]
        strongest = max((r["credited_route_count"],r["distinct_entry_targets"]) for r in areas)
        selected = [r for r in areas if (r["credited_route_count"],r["distinct_entry_targets"]) == strongest]
        if len(selected)>1:
            best_partial=max(r["partial_action_lane_paths"] for r in selected)
            selected=[r for r in selected if r["partial_action_lane_paths"]==best_partial]
        return (selected[0] if len(selected)==1 else None), diagnostics, True

    def support(self, skater, goalie, lane):
        """Keep the same event identities available at each downstream gate."""
        return {"skater_events": self.finishes[skater].get(lane, []),
                "goalie_events": self.concessions[goalie].get(lane, [])}

    def own_lane_goals(self, skater, lane, actions):
        normalized = {norm(action) for action in actions}
        return [row for row in self.finishes[skater].get(lane, ())
                if row["action"] in normalized]


def published_ready(permanent):
    digest = permanent.get("published_sha256") or ""
    return (permanent.get("published_source") ==
            "https://benhavinsports.github.io/Goals/data/player-ledger.json"
            and isinstance(digest, str) and len(digest) == 64
            and all(c in "0123456789abcdef" for c in digest))
