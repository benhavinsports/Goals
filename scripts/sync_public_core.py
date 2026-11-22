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
            # Keep the concrete scorer/goalie zone evidence that the existing
            # public card-back reader needs, without raw event logs.
            entry["survivor"] = {k: survivor[k] for k in
                                 ("playerId", "player", "routeLabel",
                                  "ownRouteZone", "gameId", "attackTeam",
                                  "goalieId", "goalieStatus", "ownedGoals",
                                  "ownShotsOnGoal", "goalieSourceUrl",
                                  "defenseSourceUrl", "deploymentSourceUrl",
                                  "routeSource")
                                 if k in survivor}
            dep = survivor.get("deployment") or {}
            if isinstance(dep, dict):
                entry["survivor"]["deployment"] = {
                    k: dep[k] for k in
                    ("EV", "PP", "line", "powerPlayUnit",
                     "status", "sourceType") if k in dep}
            area = survivor.get("independentOpponentDefense") or {}
            if isinstance(area, dict):
                entry["survivor"]["independentOpponentDefense"] = {
                    k: area[k] for k in
                    ("goalsAgainst", "gameCount", "goalsAgainstPerGame",
                     "peerMedianGoalsAgainstPerGame",
                     "independentGoalConcessionReview",
                     "classification") if k in area}
        for k in ("reason", "stoppedAt"):
            if k in game:
                entry[k] = game[k]
        if entry.get("gameId"):
            rows.append(entry)
    return rows


# The public scorer cards need actual saved gate receipts, not a PASS
# checklist or placeholder computed from a card's presence. Take only
# independently recorded original data and reduce bulky raw event structures.
MASTER = ("G0","G1","G2","G3","G4","G5","G6","G7","G8","G9",
          "G10","G10.5","G11","G12","G13","G14","G15","G16","G17","G18")
SELECTED_GATE_FIELDS = {
    "G0": ("attacker","branchStatus","directionSelectedBeforeSkaters",
           "selectedAttacker","selectedDefender","targetGoalie","weakZones"),
    "G1": ("venueRestTravel",),
    "G2": ("availability","fullPoolSize","position"),
    "G3": ("goalieSample","goalieWeakZones"),
    "G4": ("archetype","ownRelease"),
    "G5": ("shooterZone","weakZones","goalieStrengthZones"),
    "G6": ("deployment","deploymentConflict","projectedNotPromoted"),
    "G7": ("distinctGoalDates","positiveDatedShotAppearances"),
    "G8": ("neutralWhenAbsent","neverRankingShortcut"),
    "G9": ("shooterZone","redAvoid","zoneConcessionEvidence"),
    "G10": ("historicalDirectGoalRecipientVerified",
            "historicalDirectGoalRecipientVerificationMethod"),
    "G10.5": ("allAlternativesScanned","comparisonRows"),
    "G11": ("shotContinuation",),
    "G12": ("officialGoalsReconciled",),
    "G13": ("date","jersey","name"),
    "G14": ("whoAnomalyPhysicallySupported",),
    "G15": ("directFinisherEvidenceMethod","matchedOriginHasHistoricalGoal",
            "officialOwnedGoalsInMatchedOrigin","matchedOriginOwnOnNetShots",
            "officialDatedSeasonGoals",
            "fullSeasonGoalCreditsReconciledAgainstEdgeOrigins"),
    "G16": ("crossGameFinalistCompetitionRunsAfterEveryGame",
            "everyOtherActiveTeammate","includesDepthAndDefense"),
    "G17": ("goalieBranch","sourceDerivedReviewResolved"),
    "G18": ("G16FinalistDecision","G18CoreSlotGrantedOnlyAfterG16",
            "pathClassificationEvidence"),
}
DEFENSE_FIELDS = ("goalsAgainst","gameCount","goalsAgainstPerGame",
                  "peerMedianGoalsAgainstPerGame","independentGoalConcessionReview",
                  "classification","attemptsAndShotsAreContextOnly")
DEPLOYMENT_FIELDS = ("EV","PP","line","powerPlayUnit","status","sourceType")


def public_gate_evidence(run, matrix, legs):
    receipts = run.get("gameSurvivorGateReceipts") or {}
    condensed = []
    for leg in legs:
        key = str(leg["gameId"]) + ":" + str(leg["playerId"])
        rows = receipts.get(key)
        if not rows:
            matrix_leg = next((row for row in matrix.get("legs", [])
                               if str(row.get("gameId")) == str(leg["gameId"])
                               and str(row.get("playerId")) == str(leg["playerId"])), None)
            rows = (matrix_leg or {}).get("gateDetails") or []
        if len(rows) != len(MASTER) or [r.get("gate") for r in rows] != list(MASTER):
            return []
        output = []
        overlay_count = 0
        for row in rows:
            if row.get("status") != "PASS" or row.get("prePuckRecord") is not True:
                return []
            gate = row["gate"]
            raw = row.get("evidence") or {}
            visible = {k:raw[k] for k in SELECTED_GATE_FIELDS[gate] if k in raw}
            if isinstance(visible.get("deployment"),dict):
                source=visible["deployment"]
                visible["deployment"]={k:source[k] for k in DEPLOYMENT_FIELDS if k in source}
            if isinstance(visible.get("venueRestTravel"),dict):
                source=visible["venueRestTravel"]
                visible["venueRestTravel"]={k:source[k] for k in
                    ("awayRestDays","homeRestDays","slateDate") if k in source}
            if isinstance(visible.get("zoneConcessionEvidence"),dict):
                source=visible["zoneConcessionEvidence"]
                visible["zoneConcessionEvidence"]={k:source[k] for k in DEFENSE_FIELDS
                                                   if k in source}
            if isinstance(visible.get("comparisonRows"),list):
                visible["comparisonRows"]=[
                    {k:r[k] for k in ("challengerId","status","sameLane")
                     if k in r} for r in visible["comparisonRows"]]
            if isinstance(visible.get("pathClassificationEvidence"),dict):
                source=visible["pathClassificationEvidence"]
                visible["pathClassificationEvidence"]={k:source[k]
                    for k in ("path","rationale","scoringLane") if k in source}
            if isinstance(visible.get("goalieStrengthZones"),dict):
                # Only selected goalie weak zone plus historic strong-zone
                # names matter to the public "separate review" statement.
                visible["goalieStrengthZones"]={
                    z: {"goalsAgainst": v.get("goalsAgainst"),
                        "shotsAgainst": v.get("shotsAgainst")}
                    for z,v in visible["goalieStrengthZones"].items()}
            functions = row.get("originalFunctions")
            if functions is None:
                functions = raw.get("originalFunctionEvidence") or []
            functions = [
                {"step":f["step"],"status":f["status"]}
                for f in functions if isinstance(f,dict)
                and f.get("step") and f.get("status")]
            overlay_count += len(functions)
            urls = [x for x in row.get("sourceIds") or []
                    if isinstance(x,str) and x.startswith("https://")]
            if gate not in ("G8","G13") and not urls:
                return []
            output.append({
                "gate":gate,"status":"PASS","prePuckRecord":True,
                "sourceIds":urls[:8], "evidence":visible,
                "originalFunctions":functions,
            })
        if overlay_count != 16:
            return []
        condensed.append({
            "gameId":str(leg["gameId"]),
            "playerId":str(leg["playerId"]),
            "player":leg["player"],
            "stageOfGateRecords":matrix.get("stage","PROJECTED"),
            "selectedOriginalGateReceiptsComplete":True,
            "gateDetails":output,
        })
    return condensed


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
    excerpts = public_gate_evidence(run, matrix, legs)
    if not excerpts:
        print("::warning::Independent saved G18 card exists, but selected gate "
              "excerpts could not be validated; preserving previous website.")
        return None
    payload = {
        "selectedGateEvidence": excerpts,
        "selectedGateEvidenceRepresentation": "CONDENSED_EXCERPTS_OF_ACTUAL_SAVED_SELECTED_GATE_RECEIPTS",
        "gameCount": len(public_pool(run)) if run_matches else None,
        "slateGameIds": [x["gameId"] for x in public_pool(run)] if run_matches else [],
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


def preserve_source_certified_core_pool(current, payload):
    """Never erase a frozen G18 survivor card with an incomplete new G0-G17 pass.

    A later research run may legitimately have a different, unqualified player
    or no survivor for an already saved Core game. The only authoritative Core
    remains the original G18 receipt, and the older public pool keeps exactly
    those same recipients. This is read-only display continuity, not scoring
    selection or an inference that the newer research passed.
    """
    if (current.get("date")!=payload.get("date") or
            current.get("card",{}).get("fingerprint")!=
            payload.get("card",{}).get("fingerprint") or
            current.get("card",{}).get("revision")!=
            payload.get("card",{}).get("revision")):
        return payload
    old_games={str(g.get("gameId")):g for g in
               current.get("gameSurvivorPool") or []
               if isinstance(g,dict)}
    latest=payload.get("gameSurvivorPool") or []
    by_id={str(g.get("gameId")):i for i,g in enumerate(latest)}
    for leg in payload["card"]["current_legs"]:
        gid=str(leg["gameId"])
        previous=old_games.get(gid)
        if not previous or previous.get("status")!="SURVIVOR":
            continue
        saved=previous.get("survivor") or {}
        if str(saved.get("playerId"))!=str(leg["playerId"]):
            continue  # not independent proof of THIS saved Core identity
        index=by_id.get(gid)
        if index is None:
            continue
        now=latest[index]
        if (now.get("status")=="SURVIVOR" and
                str((now.get("survivor") or {}).get("playerId"))==
                str(leg["playerId"])):
            continue
        latest[index]={**previous,
            "previouslySourceCertifiedCoreSurvivorRetained":True,
            "laterIndependentResearchStage":payload.get("stage"),
            "laterResearchNotEquivalentToFrozenG18Selection":True,
            "laterResearchOutcome":now.get("status"),
            "laterResearchReason":now.get("reason"),
            "originalCoreUnchanged":True}
    payload["gameSurvivorPool"]=latest
    return payload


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
                payload=preserve_source_certified_core_pool(current,payload)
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
