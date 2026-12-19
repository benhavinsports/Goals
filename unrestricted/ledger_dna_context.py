"""One dated Master Ledger/DNA context for official G0–G10 execution."""
from collections import defaultdict

from .goal_scorer_dna import conflict_fields, get, norm, profiles, published_routes, route_join
from .permanent_gate_evidence import normalize_lane, target_lane


class LedgerDNAContext:
    def __init__(self, permanent, game_ids, cutoff, date):
        self.cutoff = cutoff
        self.permanent = permanent
        # Both the live collector and solver must make G0 from the same inputs.
        # Supplemental scouting collected after G0 is not a different G0 vote.
        self.history = profiles(route_join(
            (row, get(row, "againstTeamId"), conflict_fields(row))
            for row in published_routes(permanent, cutoff, date, game_ids)
        ))
        self.concessions = defaultdict(lambda: defaultdict(list))
        self.finishes = defaultdict(lambda: defaultdict(list))
        for skater, rows in self.history[0].items():
            for day, key, _, axes in rows:
                action, lane, target = axes[2], normalize_lane(axes[3]), axes[5]
                if not (action and lane):
                    continue
                evidence = {"event": list(key), "date": day, "action": action,
                            "target": target or None}
                self.finishes[skater][lane].append(evidence)
                if target:
                    self.concessions[key[3]][lane].append(evidence)

    def g0(self, game, zones):
        native, comparisons = target_lane(game, zones)
        # A zone label is not the mechanism. Where the published Ledger gives
        # exact concessions for both goalies, compare only documented lanes;
        # retain the native ordering rather than adding weights or counting shots.
        ids = [str(game.get(k, "")) for k in ("home_goalie", "away_goalie")]
        match = {
            (row["goalie"], row["lane"]): self.concessions[row["goalie"]].get(row["lane"], [])
            for row in comparisons
        }
        corroborated = {goalie for (goalie, _), events in match.items() if events}
        use_routes = set(ids) <= corroborated
        if use_routes:
            narrowed = {gid: {**zones[gid], "areas": {
                lane: row if match.get((gid, normalize_lane(lane)))
                else {**row, "goalsAgainst": 0}
                for lane, row in zones[gid]["areas"].items()
            }} for gid in ids}
            native, _ = target_lane(game, narrowed)
        return native, [
            {**row, "ledger_dna_concessions": match[(row["goalie"], row["lane"])]}
            for row in comparisons
        ], bool(use_routes)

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
