"""Capture exact pre-execution NHL Blender evidence for honest paired replays.

Run *before* execute() mutates/persists canonical gate/card state. Never
reconstruct a pregame database later from a postgame report. Archives are
private GitHub Actions artifacts, not Git commits or public Pages assets.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
import tempfile
import zipfile
from datetime import datetime, timezone
from pathlib import Path


def _digest(blob: bytes) -> str:
    return hashlib.sha256(blob).hexdigest()


def _clock(raw):
    value = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("Ungrounded timestamp in frozen-source ledger")
    return value.astimezone(timezone.utc)


def freeze_pregame_inputs(con, snapshot, slate_date, stage, cutoff, output_dir):
    """Write one exact as-of source bundle for whole-slate pre-puck replay.

    Missing or post-puck inputs are NEVER labeled frozen. This archiver is
    independent of scorer gate verdicts and does not elect a player.
    """
    cutoff = _clock(cutoff.isoformat() if isinstance(cutoff, datetime) else cutoff)
    games = snapshot.get("games") or []
    if not games:
        return {"status": "NO_GAMES_TO_FREEZE"}
    # Only the first full-slate, genuinely PRE-PUCK phase is an exhaustive
    # whole-slate comparable input. Later partial/frozen continuations need
    # distinct manifests and must not masquerade as early whole-slate replays.
    started = [str(g["id"]) for g in games
               if g.get("gameState") not in ("FUT", "PRE")
               or not g.get("startUTC")
               or cutoff >= _clock(g["startUTC"])]
    if started:
        return {"status": "NOT_FULL_SLATE_PREPUCK", "startedGameIds": started}
    # sqlite3.backup() cannot safely copy an open writer's uncommitted
    # transaction. Refuse to label it as frozen rather than hanging the
    # scheduled scorer workflow or silently discarding writes.
    if con.in_transaction:
        return {"status": "UNCOMMITTED_SOURCE_EVIDENCE",
                "cannotCallThisFrozen": True}
    # A source snapshot containing a pre-existing authoritative card is
    # continuation evidence, NOT an independent first-issuance replay.
    # Do not mislabel locked-card persistence as new scorer accuracy.
    has_card_table=con.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='cards'"
    ).fetchone()
    if has_card_table and con.execute(
        "SELECT 1 FROM cards WHERE slate_date=?", (slate_date,)
    ).fetchone():
        return {"status": "EXISTING_CANONICAL_CARD_CONTINUATION",
                "cannotCallThisFreshHistoricalSelection": True}
    rows = con.execute(
        "SELECT source_url, observed_at, evidence_id FROM evidence "
        "WHERE slate_date=? ORDER BY observed_at, evidence_id",
        (slate_date,)).fetchall()
    if not rows:
        return {"status": "NO_PREGAME_SOURCE_RECEIPTS"}
    bad = [str(x["evidence_id"]) for x in rows
           if _clock(x["observed_at"]) > cutoff]
    if bad:
        return {"status": "NOT_AS_OF_CUTOFF",
                "postCutoffReceiptCount": len(bad), "examples": bad[:5]}
    inventory = sorted({(x["source_url"], x["observed_at"]) for x in rows
                        if isinstance(x["source_url"], str)
                        and x["source_url"].startswith("https://")})
    if not inventory:
        return {"status": "NO_INDEPENDENT_SOURCE_INVENTORY"}
    root = Path(output_dir) / "pregame_replay_bundles"
    root.mkdir(parents=True, exist_ok=True)
    stage_name = str(stage).lower()
    path = root / f"{slate_date}-{stage_name}.zip"
    snapshot_bytes = json.dumps(snapshot, sort_keys=True, default=str,
                                separators=(",", ":")).encode("utf-8")
    with tempfile.TemporaryDirectory(prefix="nhl-frozen-pregame-") as temporary:
        db_path = Path(temporary) / "asof.sqlite"
        dest = sqlite3.connect(str(db_path))
        try:
            con.backup(dest)
        finally:
            dest.close()
        evidence_bytes = db_path.read_bytes()
        expected_snapshot = f"{slate_date}-snapshot.json"
        expected_db = f"{slate_date}-evidence.sqlite"
        manifest = {
            "start": slate_date, "end": slate_date, "stage": stage,
            "slates": {slate_date: {
                "cutoff": cutoff.isoformat(),
                "snapshot": expected_snapshot,
                "snapshotSha256": _digest(snapshot_bytes),
                "evidenceDb": expected_db,
                "evidenceDbSha256": _digest(evidence_bytes),
                "inputs": [{"source": url, "availableAt": observed}
                           for url, observed in inventory],
            }},
        }
        temporary_zip = path.with_suffix(".pending")
        try:
            with zipfile.ZipFile(temporary_zip, "w",
                                 compression=zipfile.ZIP_DEFLATED,
                                 compresslevel=8) as z:
                z.writestr("manifest.json", json.dumps(manifest, indent=2))
                z.writestr(expected_snapshot, snapshot_bytes)
                z.write(db_path, expected_db)
            temporary_zip.replace(path)
        finally:
            temporary_zip.unlink(missing_ok=True)
    return {"status": "FROZEN_FULL_SLATE_PREPUCK",
            "relativeArchivePath": str(path),
            "cutoff": cutoff.isoformat(),
            "snapshotSha256": _digest(snapshot_bytes),
            "evidenceDbSha256": _digest(evidence_bytes),
            "sourceReceiptCount": len(rows),
            "distinctSourceObservations": len(inventory),
            "archiveSizeBytes": path.stat().st_size,
            "archivesAreIndependentOfCoreOrPostgameGrades": True}
