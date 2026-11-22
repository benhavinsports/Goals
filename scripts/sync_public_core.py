"""Mirror only the source-verified G18 Core into the existing public Pages repo.

The private Goals engine is the *only* selector. This publisher never evaluates
scorers, guesses a leg, invents a gate PASS, or exposes the private database.
It is safe to repeat on the normal scheduled 5-minute lifecycle: unchanged
cards are not recommitted, and an older card cannot overwrite a newer one.
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import sys
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from nhl_true_blender_engine.storage import fingerprint
from scripts.preserved_core_receipt import verified_original_receipt

DESTINATION = "benhavinsports/NHL-true-blender"
DESTINATION_PATH = "site/data/verified-goals-core.json"
API = "https://api.github.com/repos/" + DESTINATION + "/contents/" + DESTINATION_PATH
ALLOWED_STATUSES = frozenset(("G18_SOURCE_VERIFIED", "FROZEN_GRADED"))
PHASE = {"PROJECTED": 0, "MIXED": 1, "CONFIRMED": 2}


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def public_pool(run):
    """Display-only fields, not private research logs, raw PBP or gate internals."""
    rows = []
    for game in run.get("gameSurvivorPool") or []:
        if not isinstance(game, dict):
            continue
        entry = {k: game[k] for k in
                 ("gameId", "matchup", "gameStartUTC", "status",
                  "attackTeam", "opponentTeam", "candidatesEvaluated")
                 if k in game}
        survivor = game.get("survivor")
        if isinstance(survivor, dict):
            entry["survivor"] = {k: survivor[k] for k in
                                 ("playerId", "player", "routeLabel",
                                  "ownRouteZone", "gameId")
                                 if k in survivor}
        if entry.get("gameId"):
            rows.append(entry)
    return rows


def verified_export(root, date, run_id=None):
    root = Path(root)
    card_path = root / "site_cards" / (date + ".json")
    if not card_path.is_file():
        print("No authoritative saved G18 card for " + date + "; no public update.")
        return None
    saved = read_json(card_path)
    if (saved.get("verified") is not True or
            saved.get("status") not in ALLOWED_STATUSES or
            saved.get("slateDate") != date or
            saved.get("cardId") != "NHL-" + date + "-CANONICAL"):
        print("G18 card is not verified for this date; not publishing.")
        return None
    # This independent, pre-puck receipt checks every original G0-G18
    # record, overlay operation, provenance, timestamp and saved card identity.
    matrix = verified_original_receipt(root, date, saved)
    if matrix is None:
        print("::warning::Saved G18 card has no independently certified "
              "pre-puck gate receipt yet; public Core unchanged.")
        return None
    legs = json.loads(saved["legsJson"])
    if (not isinstance(legs, list) or len(legs) not in (2, 3) or
            len({str(x["gameId"]) for x in legs}) != len(legs) or
            len({str(x["playerId"]) for x in legs}) != len(legs) or
            any(x.get("path") not in ("PRIMARY", "TRANSFER", "WHO")
                for x in legs) or
            fingerprint(legs) != saved["fingerprint"]):
        raise ValueError("Saved card fails G18 identity / distinct-games verification")
    status_path = root / "site_runs" / (date + ".json")
    run = read_json(status_path) if status_path.is_file() else {}
    # A later unresolved research pass may not revoke a *preserved* verified
    # receipt; it can, however, no longer masquerade as fully certified now.
    run_matches = (run.get("cardId") == saved["cardId"] and
                   run.get("fingerprint") == saved["fingerprint"])
    grade = json.loads(saved.get("gradeJson") or "{}")
    if grade and saved["status"] == "FROZEN_GRADED":
        sources = grade.get("officialSources") or []
        if (grade.get("legs") != len(legs) or
                type(grade.get("hits")) is not int or
                not 0 <= grade["hits"] <= len(legs) or
                grade.get("result") !=
                    ("WIN" if grade["hits"] == len(legs) else "LOSS") or
                not sources or not all(
                    isinstance(url, str) and url.startswith("https://")
                    for url in sources)):
            raise ValueError("Official frozen grade evidence is invalid")
    else:
        grade = None
    payload = {
        "date": date,
        "stage": saved["stage"],
        "verified": True,
        "cardStatus": saved["status"],
        "source": "PRIVATE_GOALS_GITHUB_ACTIONS_VERIFIED_PUBLIC_CARD_EXPORT",
        "sourceRepo": "benhavinsports/Goals",
        "sourceWorkflowRunId": str(run_id) if run_id else None,
        "sourceActionUrl": ("https://github.com/benhavinsports/Goals/actions/runs/"
                            + str(run_id)) if run_id else None,
        "sourceSnapshotDate": date,
        "statusFingerprint": saved["fingerprint"],
        "selectedCoreFullyCertified": True,
        "selectedMasterGatesAllPass": True,
        "selectedOverlayGatesAllPass": True,
        "selectedSourceAttributionGaps": [],
        "selectedExecutionOrderGaps": [],
        "card": {
            "cardId": saved["cardId"],
            "fingerprint": saved["fingerprint"],
            "revision": saved["revision"],
            "current_legs": legs,
        },
        "gameSurvivorPool": public_pool(run) if run_matches else [],
        "postgameGrade": grade,
        "publicProjectionOnly": saved["stage"] == "PROJECTED",
        "noNewScorerDecisionMadeByPublisher": True,
        "exportVersion": 2,
    }
    return payload


def api_request(token, method="GET", data=None):
    headers = {
        "Accept": "application/vnd.github+json",
        "Authorization": "Bearer " + token,
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "nhl-true-blender-verified-core-sync",
    }
    if data is not None:
        headers["Content-Type"] = "application/json"
    request = Request(
        API, method=method, headers=headers,
        data=json.dumps(data).encode("utf-8") if data is not None else None)
    try:
        with urlopen(request, timeout=35) as response:
            return json.load(response)
    except HTTPError as err:
        if err.code == 404 and method == "GET":
            return None
        raise RuntimeError("Public Pages repo sync failed: GitHub HTTP "
                           + str(err.code) + " for " + method) from err
    except URLError as err:
        raise RuntimeError("Public Pages repo network error") from err


def stable_payload(value):
    # A new runner ID alone must not generate another public Pages deployment.
    return {k: v for k, v in value.items()
            if k not in ("sourceWorkflowRunId", "sourceActionUrl")}


def sync(root, date, token, run_id=None):
    payload = verified_export(root, date, run_id)
    if payload is None:
        return "NO_VERIFIED_CHANGE"
    if not token:
        raise RuntimeError(
            "PUBLIC_SITE_PUSH_TOKEN is not configured in the private Goals "
            "Actions secrets; cross-repository automatic sync is not enabled")
    previous = api_request(token)
    current = None
    sha = None
    if previous:
        sha = previous.get("sha")
        encoded = previous.get("content")
        if isinstance(encoded, str) and previous.get("encoding") == "base64":
            current = json.loads(base64.b64decode(encoded).decode("utf-8"))
        else:
            raise RuntimeError("Public site card not readable as canonical JSON")
        if (current.get("verified") is True and
                current.get("card") and current.get("date")):
            old_date = current["date"]
            old_card = current["card"]
            if old_date > date:
                print("Public Pages already has a later slate: leaving it intact.")
                return "NEWER_PUBLIC_CARD"
            if old_date == date:
                old_revision = int(old_card.get("revision", 0))
                new_revision = int(payload["card"]["revision"])
                if old_revision > new_revision:
                    raise RuntimeError("Refusing to downgrade public G18 revision")
                if (old_revision == new_revision and
                        old_card.get("fingerprint") != payload["card"]["fingerprint"]):
                    raise RuntimeError("Same G18 revision has conflicting Core players")
                if (PHASE.get(current.get("stage"), 0) >
                        PHASE.get(payload["stage"], 0)):
                    raise RuntimeError("Refusing to downgrade confirmed Core stage")
                if (current.get("cardStatus") == "FROZEN_GRADED" and
                        payload["cardStatus"] != "FROZEN_GRADED"):
                    raise RuntimeError("Refusing to erase an official frozen grade")
                if stable_payload(current) == stable_payload(payload):
                    print("Verified public card unchanged; skipping GitHub commit.")
                    return "UNCHANGED"
    encoded = base64.b64encode(
        (json.dumps(payload, sort_keys=True, separators=(",", ":"))
         + "\n").encode("utf-8")).decode("ascii")
    body = {
        "message": "Sync source-verified " + date + " G18 Core from private Goals",
        "branch": "main",
        "content": encoded,
    }
    if sha:
        body["sha"] = sha
    updated = api_request(token, "PUT", body)
    print("Synced original certified Core to public Pages: "
          + date + " / " + payload["card"]["cardId"] +
          " / commit " + str((updated.get("commit") or {}).get("sha")))
    return "PUBLISHED"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", default="state")
    parser.add_argument("--date", required=True)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    payload = verified_export(args.root, args.date, os.getenv("GITHUB_RUN_ID"))
    if args.dry_run:
        if payload:
            print(json.dumps({
                "cardId": payload["card"]["cardId"],
                "fingerprint": payload["card"]["fingerprint"],
                "legCount": len(payload["card"]["current_legs"]),
                "verified": True,
                "sourceProof": "INDEPENDENT_SAVED_PREPUCK_GATES",
            }))
        return 0
    if payload is None:
        return 0
    try:
        result = sync(args.root, args.date,
                      os.getenv("PUBLIC_SITE_PUSH_TOKEN", "").strip(),
                      os.getenv("GITHUB_RUN_ID"))
        print("PUBLIC_CORE_SYNC_STATUS=" + result)
    except (RuntimeError, ValueError, OSError) as exc:
        print("::error::" + str(exc), file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
