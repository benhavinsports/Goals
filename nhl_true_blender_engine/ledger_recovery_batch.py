"""Resolve a narrow part of the Ledger queue from the already archived NHL plays."""
import argparse
from collections import Counter, defaultdict
import hashlib
import json
from pathlib import Path
import zipfile

from .ledger_identity_evidence import build, canonical

ROOT = "phase1-source-archive/"
# Unlike a wrist/snap/slap shot label, these official labels directly document
# a redirection. They do not establish location, archetype, or goalie target.
REDIRECT = {"tip-in", "deflected"}


def disposition(field, facts, play, game):
    details = play["details"]
    goalie = details.get("goalieInNetId")
    shot = details.get("shotType")
    if field == "finishingAction" and shot in REDIRECT and goalie:
        return "source_backed", "deflection"
    if field == "goalieTarget" and facts["empty_net"] and goalie is None:
        team = details.get("eventOwnerTeamId")
        code = play.get("situationCode") or ""
        teams = (game["awayTeam"]["id"], game["homeTeam"]["id"])
        if len(code) == 4 and code.isascii() and code.isdecimal() and team in teams:
            defending_goalie = code[3] if team == teams[0] else code[0]
            if defending_goalie == "0":
                return "not_applicable_empty_net", None
    return None


def verified_goal_plays(scope, ledger, archive, event_ids):
    """Yield only archive-backed, identity-matched credited goals."""
    manifest = json.loads(archive.read(ROOT + "manifest.json"))
    identity = build(ledger)
    season, cutoff = identity["season"], identity["snapshot_as_of"]
    if any((q["season"], q.get("as_of", q.get("ledger_as_of"))) != (season, cutoff)
           for q in (scope, manifest)):
        raise ValueError("Queue, archive and Ledger must use the same snapshot")
    receipts = defaultdict(list)
    for receipt in identity["receipts"]:
        if receipt["entity_id"] in event_ids:
            receipts[receipt["entity_id"]].append(receipt)
    for gid, capture in sorted(manifest["games"].items()):
        source = f"https://api-web.nhle.com/v1/gamecenter/{gid}/play-by-play"
        path = capture["raw_payload_reference"]
        raw = archive.read(ROOT + path)
        digest = hashlib.sha256(raw).hexdigest()
        if digest != capture["raw_payload_sha256"] or capture["source_uri"] != source:
            raise ValueError(f"Archive integrity check failed: {gid}")
        game = json.loads(raw)
        if str(game["id"]) != gid:
            raise ValueError(f"Archived game identity disagrees: {gid}")
        for play in game["plays"]:
            if play["typeDescKey"] != "goal":
                continue
            event = f"nhl:game:{gid}:event:{play['eventId']}"
            if event not in event_ids:
                continue
            choices = receipts[event]
            if len({canonical(r["normalized_value"]) for r in choices}) != 1:
                continue
            r = next((r for r in choices if manifest["ledger_receipt_links"].get(r["evidence_id"], {}).get("status") == "matches"
                      and manifest["ledger_receipt_links"][r["evidence_id"]].get("capture_id") == capture["capture_id"]), None)
            if not r:
                continue
            facts, d = r["normalized_value"], play["details"]
            goalie = d.get("goalieInNetId")
            if (facts["scorer"] != f"nhl:player:{d.get('scoringPlayerId')}"
                or facts["goalie"] != (f"nhl:player:{goalie}" if goalie else None)
                or facts["game_date"] != game["gameDate"]
                or facts["period"] != play["periodDescriptor"]["number"]
                or facts["period_time"] != play["timeInPeriod"]):
                continue
            yield event, facts, play, game, r, capture


def recover(queue, ledger, archive):
    jobs = defaultdict(dict)
    for check in queue["event_review_queue"]:
        if check["state"] == "not_documented" and check["field"] in ("goalieTarget", "finishingAction"):
            jobs[check["event_id"]][check["field"]] = check
    resolved, active = [], set()
    for event, facts, play, game, r, capture in verified_goal_plays(queue, ledger, archive, jobs):
        d = play["details"]
        source = capture["source_uri"]
        digest = capture["raw_payload_sha256"]
        path = capture["raw_payload_reference"]
        for field in sorted(jobs[event]):
            result = disposition(field, facts, play, game)
            if not result:
                continue
            row = {"event_id": event, "field": field, "status": result[0], "value": result[1],
                   "game_date": facts["game_date"], "scorer": facts["scorer"], "goalie": facts["goalie"],
                   "shot_type": d.get("shotType"), "situation_code": play.get("situationCode"),
                   "source_uri": source, "captured_at": capture["retrieved_at"], "capture_id": capture["capture_id"],
                   "raw_payload_sha256": digest, "raw_payload_reference": path,
                   "official_evidence_id": r["evidence_id"],
                   "affected_roles": jobs[event][field]["affected_roles"]}
            key = (event, field)
            if key in active:
                raise ValueError(f"Duplicate goal-field: {key}")
            active.add(key)
            resolved.append(row)
    remaining = [j for j in queue["event_review_queue"] if (j["event_id"], j["field"]) not in active]
    return {"schema_version": 1, "as_of": queue["as_of"], "season": queue["season"],
            "resolved": resolved, "remaining_event_review_queue": remaining,
            "profile_recovery_queue": queue["profile_recovery_queue"],
            "coverage": {"before": len(queue["event_review_queue"]), "after": len(remaining),
                         "dispositions": dict(Counter((x["status"] for x in resolved))),
                         "disputed_remaining": sum(x["state"] == "disputed" for x in remaining)}}


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    for name in ("queue", "ledger", "archive", "output"):
        cli.add_argument(name, type=Path)
    args = cli.parse_args()
    with zipfile.ZipFile(args.archive) as archive:
        result = recover(json.loads(args.queue.read_bytes()), json.loads(args.ledger.read_bytes()), archive)
    args.output.write_text(canonical(result) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
