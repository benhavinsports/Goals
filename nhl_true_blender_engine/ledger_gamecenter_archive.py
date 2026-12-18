"""Archive exact NHL Gamecenter response bodies and link them to Ledger goal evidence."""

from argparse import ArgumentParser
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import time
from urllib.request import Request, urlopen

from .ledger_identity_evidence import CLAIM_FIELDS, canonical, number_id, official_goal, recheck_receipts, sha
from .player_ledger_official import API, extract


def fetch(uri):
    for attempt in range(3):
        try:
            request = Request(uri, headers={"User-Agent": "Mozilla/5.0", "Accept-Encoding": "identity"})
            with urlopen(request, timeout=20) as response:
                if response.geturl() != uri or response.status != 200:
                    raise ValueError("Unexpected NHL response origin or status")
                if response.headers.get("Content-Encoding", "identity").lower() != "identity":
                    raise ValueError("Unexpected NHL response encoding")
                return response.read()
        except OSError:
            if attempt == 2:
                raise
            time.sleep(attempt + 1)


def put_blob(root, body):
    digest = sha256(body).hexdigest()
    target = root / digest
    try:
        with target.open("xb") as out:
            out.write(body)
    except FileExistsError:
        if sha256(target.read_bytes()).hexdigest() != digest:
            raise ValueError(f"Archive blob hash mismatch: {digest}")
    return digest


def capture(game, root, season, downloader=fetch):
    gid = number_id(game, season[:4] + r"02[0-9]{4}")
    uri = f"{API}/gamecenter/{gid}/play-by-play"
    body = downloader(uri)
    retrieved = datetime.now(timezone.utc).isoformat()
    payload = json.loads(body)
    if str(payload["id"]) != gid:
        raise ValueError(f"NHL response game ID does not match {gid}")
    rows, _ = extract(payload, retrieved)
    claims = {}
    for row in rows:
        receipt = official_goal(row, season)
        if receipt["source_record_id"] in claims:
            raise ValueError(f"Duplicate NHL event key {receipt['source_record_id']}")
        claims[receipt["source_record_id"]] = receipt["normalized_value"]
    digest = put_blob(root, body)
    observation = {
        "source_uri": uri,
        "retrieved_at": retrieved,
        "raw_payload_sha256": digest,
        "raw_payload_reference": f"blobs/{digest}",
        "credited_goal_count": len(claims),
    }
    return {"capture_id": "sha256:" + sha(observation), **observation}, claims


def archive(bundle, directory, downloader=fetch, workers=8):
    season = number_id(bundle["season"], r"[0-9]{8}")
    receipts = recheck_receipts(bundle["receipts"], season)
    by_game = defaultdict(list)
    for row in receipts:
        by_game[row["source_record_id"].split("/")[0]].append(row)
    if not by_game:
        raise ValueError("No official goal receipts to link")
    directory.mkdir()
    root = directory / "blobs"
    root.mkdir()

    def check(item):
        gid, requested = item
        try:
            observation, claims = capture(gid, root, season, downloader)
        except (OSError, ValueError, KeyError, TypeError) as err:
            return gid, {"error": str(err)}, {}
        links = {}
        for row in requested:
            raw = claims.get(row["source_record_id"])
            disagreements = sorted(k for k in CLAIM_FIELDS if raw is not None and raw[k] != row["normalized_value"][k])
            links[row["evidence_id"]] = {
                "capture_id": observation["capture_id"],
                "source_record_id": row["source_record_id"],
                "status": "not_in_current_response" if raw is None else "differs" if disagreements else "matches",
                "conflicting_fields": disagreements,
            }
            if disagreements:
                links[row["evidence_id"]]["upstream_normalized_value"] = raw
        return gid, observation, links

    games, links = {}, {}
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for gid, observation, game_links in pool.map(check, sorted(by_game.items())):
            games[gid] = observation
            links.update(game_links)
    manifest = {
        "schema_version": 1, "season": season, "ledger_as_of": bundle["snapshot_as_of"],
        "source_capture_scope": "later_retrieval_not_original_ledger_observation",
        "games": games, "ledger_receipt_links": links,
        "coverage": {
            "games_requested": len(by_game), "games_captured": sum("capture_id" in g for g in games.values()),
            "receipts_requested": len(receipts),
            "receipts_matched": sum(r["status"] == "matches" for r in links.values()),
            "receipts_differing": sum(r["status"] == "differs" for r in links.values()),
            "receipts_not_in_response": sum(r["status"] == "not_in_current_response" for r in links.values()),
            "receipts_unchecked": len(receipts) - len(links),
        },
    }
    with (directory / "manifest.json").open("x", encoding="utf-8") as out:
        out.write(canonical(manifest) + "\n")
    return manifest


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("evidence_bundle", type=Path)
    parser.add_argument("new_archive_directory", type=Path)
    args = parser.parse_args()
    manifest = archive(json.loads(args.evidence_bundle.read_text()), args.new_archive_directory)
    coverage = manifest["coverage"]
    print(canonical(coverage))
    return int(coverage["receipts_matched"] != coverage["receipts_requested"])


if __name__ == "__main__":
    raise SystemExit(main())
