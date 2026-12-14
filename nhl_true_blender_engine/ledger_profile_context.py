"""Add dated, source-specific context to Phase 2 previews, never to Blender gates."""

import argparse
from collections import Counter, defaultdict
from datetime import date, datetime
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import re
from urllib.parse import urlparse
from zipfile import ZipFile

from .ledger_identity_evidence import canonical, player_id, sha


def when(value):
    try:
        result = datetime.fromisoformat(value)
        return result if result.utcoffset() is not None else None
    except (ValueError, TypeError):
        return None


def dated(value, cutoff):
    parsed = when(value)
    return parsed is not None and parsed <= cutoff


def host(uri, domains):
    try:
        parsed = urlparse(uri)
        return parsed.scheme == "https" and parsed.hostname in domains and not parsed.username and not parsed.password
    except (ValueError, TypeError, AttributeError):
        return False


def normalized_id(value):
    try:
        return player_id(value)
    except ValueError:
        return None


def add_receipt(kind, pid, source, observed, value, **metadata):
    record = {"kind":kind,"player_id":pid,"source_uri":source,"observed_at":observed,
              "value":value, **metadata}
    return {"receipt_id":"sha256:" + sha(record), **record}


def read_artifact(path, expected):
    body = Path(path).read_bytes()
    digest = sha256(body).hexdigest()
    if digest != expected:
        raise ValueError("Deployment artifact does not match its recorded SHA-256")
    with ZipFile(BytesIO(body)) as archive:
        files = []
        for name in ("ledger.json", "roster.json"):
            matches = [entry for entry in archive.infolist() if entry.filename == name]
            if len(matches)!=1 or matches[0].file_size > 100_000_000:
                raise ValueError(f"Invalid deployment archive member {name}")
            files.append(json.loads(archive.read(matches[0])))
    return (*files,digest)


def enrich(preview, snapshot, run, roster, artifact_hash, artifact_uri):
    season = preview["season"]
    if season != snapshot["official_season_coverage"]["season"] or preview["ledger_as_of"] != snapshot["as_of"]:
        raise ValueError("Profile and published Ledger snapshots disagree")
    cutoff = when(snapshot["generated_at"])
    run_at = when(run["as_of"])
    day = date.fromisoformat(run["slate"]["date"])
    if not cutoff or not run_at or run_at > cutoff or day.year not in (int(season[:4]),int(season[4:])):
        raise ValueError("Deployment archive must be from the Ledger season and known by publication")
    if not host(artifact_uri, {"github.com"}) or not re.fullmatch(r"[a-f0-9]{64}",artifact_hash):
        raise ValueError("Deployment archive origin and digest are required")
    counts = Counter()
    saved = {}
    games = {str(g["game_id"]):g for g in run["games"] if g.get("date") == str(day) and
             re.fullmatch(season[:4] + r"02[0-9]{4}",str(g["game_id"]))}
    context = defaultdict(dict)
    def store(pid, group, receipt):
        context[pid].setdefault(group,{})[receipt["receipt_id"]] = receipt

    for kind, role in (("skaters","skater"),("goalies","goalie")):
        for row in snapshot[kind].values():
            pid = player_id(row["player_id"])
            saved[pid,role] = row
            edge = row.get("scouting",{}).get("edge") or {}
            endpoint = "skater" if role=="skater" else "goalie"
            exact = f"https://api-web.nhle.com/v1/edge/{endpoint}-shot-location-detail/{row['player_id']}/{season}/2"
            if edge.get("source")==exact and edge.get("areas") and dated(edge.get("published_at"),cutoff):
                store(pid, "edge_" + role, add_receipt("nhl_edge_rink_origin",pid,exact,edge["published_at"],edge,
                      season=season,role=role,scope="rink_origin_not_goal_mouth"))
            elif edge:
                counts["edge_rows_excluded"] += 1
            money = row.get("moneypuck") or {}
            inventory = snapshot["source_inventory"]
            uri = inventory.get("moneypuck_source")
            observed = inventory.get("moneypuck_observed_at")
            digest = inventory.get("moneypuck_sha256",{}).get(kind)
            if (money.get("situations") and normalized_id(money.get("player_id"))==pid and
                host(uri,{"moneypuck.com","www.moneypuck.com"}) and dated(observed,cutoff) and
                isinstance(digest,str) and re.fullmatch(r"[a-f0-9]{64}",digest)):
                store(pid,"moneypuck_" + role,add_receipt("moneypuck_season_context",pid,uri,observed,money,
                      season=season,role=role,reported_source_sha256=digest,scope="context_not_player_or_goalie_classification"))
            elif money:
                counts["moneypuck_rows_excluded"] += 1
    membership = set()
    def deployment_identity(row):
        pid = normalized_id(row.get("player_id"))
        gid, team = str(row.get("game_id")), row.get("team")
        game = games.get(gid, {})
        if (pid,"skater") not in saved or not isinstance(team, str) or not team:
            return None
        for side in ("home","away"):
            if team == game.get(side+"_team") and pid.rsplit(":",1)[-1] in {str(x) for x in game.get(side+"_skater_ids",[])}:
                start = when(game.get("start_utc"))
                observed = when(row.get("published_at"))
                mode = row.get("mode")
                if (observed and start and observed <= run_at and observed < start and
                    mode in ("projected","confirmed") and row.get("confirmed") is (mode=="confirmed") and
                    row.get("date",str(day))==str(day)):
                    return pid,gid,team,mode
        return None

    for row in roster:
        key = deployment_identity(row)
        if not key or not host(row.get("identity_source"),{"api-web.nhle.com"}) or not host(row.get("source"),{"www.rotowire.com","rotowire.com","api-web.nhle.com"}):
            counts["lineup_rows_excluded"] += 1
            continue
        pid,gid,team,mode = key
        membership.add(key)
        # The archived row preserves availability/unit source fields separately from roster identity.
        store(pid,"lineup",add_receipt("dated_lineup",pid,row["source"],row["published_at"],row,
              game_id=gid,game_date=str(day),team=team,mode=mode,artifact_sha256=artifact_hash))
    for row in run["deployments"]:
        key = deployment_identity(row)
        if not key or key not in membership or not host(row.get("source"),{"www.rotowire.com","rotowire.com","api-web.nhle.com"}):
            counts["deployment_rows_excluded"] += 1
            continue
        pid,gid,team,mode = key
        store(pid,"deployment",add_receipt("dated_deployment",pid,row["source"],row["published_at"],row,
              game_id=gid,game_date=str(day),team=team,mode=mode,artifact_sha256=artifact_hash))

    for gid, game in games.items():
        uri, observed = game.get("source"), game.get("published_at")
        start, seen = when(game.get("start_utc")), when(observed)
        mode = game.get("mode")
        for side in ("home","away"):
            pid = normalized_id(game.get(side+"_goalie"))
            status = game.get(side+"_goalie_status")
            if (not seen or not start or not seen <= run_at or not seen < start or
                not host(uri,{"www.rotowire.com","rotowire.com","api-web.nhle.com"}) or
                (pid,"goalie") not in saved or status not in ("EXPECTED","CONFIRMED") or
                mode not in ("projected","confirmed") or mode=="confirmed" and status!="CONFIRMED"):
                counts["goalie_starter_rows_excluded"] += 1
                continue
            team = game[side+"_team"]
            value = {"side":side,"team":team,"source_status":status,"confirmed":status=="CONFIRMED"}
            store(pid,"goalie_start",add_receipt("dated_goalie_start",pid,uri,observed,value,
                  game_id=gid,game_date=str(day),team=team,mode=mode,artifact_sha256=artifact_hash))

    cards = {}
    for pid, card in preview["cards"].items():
        groups = {}
        for group in ("edge_skater","edge_goalie","moneypuck_skater","moneypuck_goalie","lineup","deployment","goalie_start"):
            if (group.endswith("_skater") or group.endswith("_goalie")) and group.rsplit("_",1)[-1] not in card["roles"]:
                continue
            if group in ("lineup","deployment") and "skater" not in card["roles"]:
                continue
            if group == "goalie_start" and "goalie" not in card["roles"]:
                continue
            receipts = [value for _,value in sorted(context[pid].get(group,{}).items())]
            groups[group] = {"status":"documented" if receipts else "not_in_source_snapshot","receipts":receipts}
            if receipts:
                counts[group+"_players"] += 1
                counts[group+"_receipts"] += len(receipts)
        cards[pid] = {**card,"external_context":groups}
    return {**preview,"cards":cards,"context_coverage":dict(counts),
            "context_scope":{"published_ledger_at":snapshot["generated_at"],"deployment_slate":str(day),
                 "deployment_archive_uri":artifact_uri,"deployment_archive_sha256":artifact_hash}}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for name in ("preview","ledger","deployment_zip","output"):
        p.add_argument(name,type=Path)
    p.add_argument("--artifact-sha256",required=True)
    p.add_argument("--artifact-url",required=True)
    args = p.parse_args()
    run, roster, digest = read_artifact(args.deployment_zip,args.artifact_sha256)
    out = enrich(json.loads(args.preview.read_bytes()),json.loads(args.ledger.read_bytes()),run,roster,digest,args.artifact_url)
    with args.output.open("x",encoding="utf-8") as f:
        f.write(canonical(out)+"\n")
    print(canonical(out["context_coverage"]))


if __name__ == "__main__":
    main()
