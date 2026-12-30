"""Persist the native result without dropping evidence to fit Git blob limits."""
import gzip
import hashlib
import json

LIMIT = 90 * 1024 * 1024


def save_card(path, result, *, exclusive=False):
    raw = (json.dumps(result, separators=(",", ":")) + "\n").encode()
    if len(raw) > LIMIT:
        digest = hashlib.sha256(raw).hexdigest()
        archive = path.parent / "evidence" / path.stem / (digest + ".json.gz")
        archive.parent.mkdir(parents=True, exist_ok=True)
        compressed = gzip.compress(raw, compresslevel=5, mtime=0)
        if len(compressed) > LIMIT:
            raise ValueError("Compressed native evidence exceeds safe Git blob size")
        if not archive.exists():
            with archive.open("xb") as stream:
                stream.write(compressed)
        if gzip.decompress(archive.read_bytes()) != raw:
            raise ValueError("Native evidence round trip failed")
        # Keep the issued legs, identity receipts, G7 revision inputs and final decisions.
        summary = {k: v for k, v in result.items() if k not in ("evaluated", "gate_trace")}
        summary["gate_trace"] = {k: result["gate_trace"][k] for k in ("G7", "G10")}
        summary["full_result"] = {"path": str(archive), "sha256_uncompressed": digest,
                                  "encoding": "gzip", "bytes": len(raw)}
        raw = (json.dumps(summary, separators=(",", ":")) + "\n").encode()
        if len(raw) > LIMIT:
            raise ValueError("Issued card summary exceeds safe Git blob size")
    with path.open("xb" if exclusive else "wb") as stream:
        stream.write(raw)


def _complete_trace(card):
    """Recover the lossless historical native trace before comparing evidence."""
    if card.get("gate_trace", {}).get("G0", {}).get("records") is not None:
        return card
    from pathlib import Path
    info = card.get("full_result") or {}
    if not info.get("path") or info.get("encoding") != "gzip":
        return {}
    raw = gzip.decompress(Path(info["path"]).read_bytes())
    if hashlib.sha256(raw).hexdigest() != info.get("sha256_uncompressed"):
        raise ValueError("Archived native card evidence checksum mismatch")
    return json.loads(raw)


def reviewed_g0_coverage_revision(prior, result, *, issued, review_index=None):
    """Authorize only a newly sourced, pregame restoration of full slate G0/G1.

    This is not a selection routine. The caller still checks the exact native
    G9/G10 card and certification. Neither a mere refreshed timestamp nor a
    differently ranked card is evidence of a gate-changing correction.
    """
    from datetime import datetime
    from nhl_true_blender_engine.player_ledger_snapshot_review import load_live_all

    def instant(v):
        return datetime.fromisoformat(v.replace("Z", "+00:00"))

    old = _complete_trace(prior)
    if not old or result.get("date") != prior.get("date") or result.get("pregame") is not True:
        return None
    if result.get("official_input_capture", {}).get("frozen_game_ids"):
        return None
    if not prior.get("as_of") or not result.get("as_of"):
        return None
    a, b = instant(prior["as_of"]), instant(result["as_of"])
    if not a < b <= issued:
        return None
    if not result.get("certified") or result.get("blocking_errors"):
        return None
    prior_games = {str(g["game_id"]): g["start_utc"] for g in old.get("games", [])}
    current_games = {str(g["game_id"]): g["start_utc"] for g in result.get("games", [])}
    if not prior_games or prior_games != current_games or any(issued >= instant(x) for x in current_games.values()):
        return None

    def resolved(card):
        tr = card.get("gate_trace", {})
        return {str(x["game_id"]): x for x in tr.get("G0", {}).get("records", []) if x.get("attacking_side") and x.get("target_goalie") and x.get("target_shot_origin_zone")}

    before, after = resolved(old), resolved(result)
    complete_g1 = {str(r["game_id"]) for r in result.get("gate_trace", {}).get("G1", {}).get("records", []) if r.get("complete")}
    expected = set(current_games)
    if not set(before) < set(after) == expected or complete_g1 != expected:
        return None
    # Do not let a different goalie or lane in an already resolved game piggyback
    # on an unrelated correction. Such changes need their own revision review.
    for g in before:
        if any(before[g].get(k) != after[g].get(k) for k in ("attacking_side", "target_goalie", "target_shot_origin_zone")):
            return None
    old_sha = prior.get("goal_scorer_dna_receipt", {}).get("master_ledger_sha256")
    new_sha = result.get("goal_scorer_dna_receipt", {}).get("master_ledger_sha256")
    if not old_sha or not new_sha or old_sha == new_sha:
        return None
    index = load_live_all(as_of=result["as_of"]) if review_index is None else review_index
    receipts = []
    for g in sorted(set(after) - set(before)):
        row = after[g]
        selected = row.get("selected_edge_evidence") or {}
        source_fields = []
        for event in selected.get("ledger_dna_concessions", []):
            identity = tuple(map(str, event.get("event", [])))
            if len(identity) != 4 or identity[3] != str(row["target_goalie"]):
                continue
            review = index.get(identity) or {}
            for field, details in (review.get("fields") or {}).items():
                if field not in ("edgeArea", "goalieTarget", "finishingAction"):
                    continue
                stamp = (review.get("review_field_publications") or {}).get(field, review.get("review_published_at"))
                if not stamp or not a < instant(stamp) <= b or details.get("disposition", "verified") != "verified":
                    continue
                valid_value = {"edgeArea": row["target_shot_origin_zone"], "goalieTarget": event.get("target"), "finishingAction": event.get("action")}[field]
                if details.get("value") != valid_value or not details.get("source") or not details.get("source_sha256"):
                    continue
                source_fields.append({"goal_event": list(identity), "field": field, "value": valid_value,
                                      "source": details["source"], "source_sha256": details["source_sha256"], "review_published_at": stamp})
        if not source_fields:
            return None
        receipts.append({"game_id": g, "attack_side": row["attacking_side"], "target_goalie": row["target_goalie"],
                         "target_lane": row["target_shot_origin_zone"], "reviewed_fields": source_fields})
    return {"reason": "full-slate G0 coverage restored by newly reviewed credited goal evidence",
            "old_master_ledger_sha256": old_sha, "new_master_ledger_sha256": new_sha,
            "prior_resolved_games": sorted(before), "current_resolved_games": sorted(after),
            "gate_changing_evidence": receipts}
