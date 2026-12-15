"""Build dated, source-preserving roster, deployment and goalie-start context.

These are historical observations only. Projected line assignments and roles are
never promoted to confirmed current deployment.
"""
from collections import defaultdict
import json


def _stamp(row):
    return str(row.get("published_at") or row.get("snapshot_as_of") or row.get("snapshot_created_at") or "")


def _metadata(row, snapshot):
    out = dict(row)
    out["snapshot_artifact_id"] = str(snapshot.get("artifact_id") or "")
    out["snapshot_artifact_name"] = snapshot.get("artifact_name")
    out["snapshot_artifact_digest"] = snapshot.get("artifact_digest")
    out["snapshot_created_at"] = snapshot.get("artifact_created_at")
    out["snapshot_as_of"] = snapshot.get("as_of")
    out["snapshot_date"] = snapshot.get("date")
    return out


def _keep_latest(bucket, player_id, key, row):
    previous = bucket[player_id].get(key)
    if previous is None or (_stamp(row), str(row.get("snapshot_created_at") or "")) >= (
        _stamp(previous), str(previous.get("snapshot_created_at") or "")
    ):
        bucket[player_id][key] = row


def _goal_key(row):
    goal = row.get("role_evidence_goal") or {}
    return str(goal.get("gameId") or goal.get("game_id") or ""), str(goal.get("eventId") or goal.get("event_id") or "")


def build_context(snapshots):
    """Merge archived input artifacts into per-player dated observations."""
    lineup = defaultdict(dict)
    deployment = defaultdict(dict)
    goalie_starts = defaultdict(dict)
    stamps = []
    artifact_ids = set()

    for snapshot in snapshots or []:
        artifact_id = str(snapshot.get("artifact_id") or "")
        if artifact_id:
            artifact_ids.add(artifact_id)
        as_of = str(snapshot.get("as_of") or "")
        created = str(snapshot.get("artifact_created_at") or "")
        if as_of:
            stamps.append(as_of)
        if created:
            stamps.append(created)

        for raw in snapshot.get("roster") or []:
            pid = str(raw.get("player_id") or "")
            game_id = str(raw.get("game_id") or "")
            if not pid.isdecimal() or not game_id:
                continue
            row = _metadata(raw, snapshot)
            units = tuple(sorted(str(x) for x in (row.get("projected_units") or []) if x))
            key = (
                game_id, str(row.get("team") or ""), str(row.get("mode") or ""),
                bool(row.get("confirmed")), str(row.get("availability") or ""), units,
            )
            _keep_latest(lineup, pid, key, row)

        for raw in snapshot.get("deployments") or []:
            pid = str(raw.get("player_id") or "")
            game_id = str(raw.get("game_id") or "")
            if not pid.isdecimal() or not game_id:
                continue
            row = _metadata(raw, snapshot)
            key = (
                game_id, str(row.get("team") or ""), str(row.get("unit") or ""),
                str(row.get("role") or ""), str(row.get("role_projection_method") or ""),
                bool(row.get("not_current_role_confirmation")), _goal_key(row),
                str(row.get("role_evidence_source") or ""),
            )
            _keep_latest(deployment, pid, key, row)

        for game in snapshot.get("games") or []:
            game_id = str(game.get("game_id") or "")
            if not game_id:
                continue
            for side, other in (("away", "home"), ("home", "away")):
                pid = str(game.get(f"{side}_goalie") or "")
                if not pid.isdecimal():
                    continue
                goalie_status = game.get(f"{side}_goalie_status")
                goalie_confirmed = str(goalie_status or "").upper() == "CONFIRMED"
                row = {
                    "game_id": game_id,
                    "date": game.get("date") or snapshot.get("date"),
                    "goalie_id": pid,
                    "team": game.get(f"{side}_team"),
                    "opponent": game.get(f"{other}_team"),
                    "home_away": side,
                    "goalie_status": goalie_status,
                    "mode": "confirmed" if goalie_confirmed else game.get("mode"),
                    "confirmed": goalie_confirmed,
                    "game_mode": game.get("mode"),
                    "game_confirmed": game.get("confirmed"),
                    "start_utc": game.get("start_utc"),
                    "source": game.get("source"),
                    "lineup_source": game.get("lineup_source"),
                    "published_at": game.get("published_at"),
                }
                row = _metadata(row, snapshot)
                key = (
                    game_id, side, str(row.get("team") or ""),
                    str(row.get("goalie_status") or ""), str(row.get("mode") or ""),
                    bool(row.get("confirmed")),
                )
                _keep_latest(goalie_starts, pid, key, row)

    def sorted_rows(mapping):
        return {
            pid: sorted(rows.values(), key=lambda row: (_stamp(row), str(row.get("snapshot_created_at") or "")), reverse=True)
            for pid, rows in sorted(mapping.items())
        }

    skaters = {}
    for pid in sorted(set(lineup) | set(deployment)):
        skaters[pid] = {
            "lineup_observations": sorted(lineup.get(pid, {}).values(), key=lambda row: (_stamp(row), str(row.get("snapshot_created_at") or "")), reverse=True),
            "deployment_observations": sorted(deployment.get(pid, {}).values(), key=lambda row: (_stamp(row), str(row.get("snapshot_created_at") or "")), reverse=True),
        }
    goalies = {
        pid: {
            "goalie_start_observations": rows,
        }
        for pid, rows in sorted_rows(goalie_starts).items()
    }
    return {
        "schema_version": 1,
        "as_of": max(stamps) if stamps else None,
        "source_artifact_count": len(artifact_ids),
        "source_snapshot_count": len(snapshots or []),
        "skaters": skaters,
        "goalies": goalies,
    }
