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


def reviewed_pregame_roster_revision(prior, result, *, issued):
    """Assemble a revision from already-issued legs and exact native per-game G9.

    This never reranks candidates, introduces a new gate, or changes a started
    game. A full original card and the actual new native receipt are both
    required; a frozen-slate G10 refusal is not an authorization to hand-fill.
    """
    from copy import deepcopy
    from datetime import datetime
    import re
    import base64
    def instant(v):
        t=datetime.fromisoformat(v.replace("Z","+00:00"))
        if t.tzinfo is None: raise ValueError("Missing timezone")
        return t
    def ident(p):return (str(p["game_id"]),str(p["player_id"]))
    if not prior.get("verified") or not prior.get("certified") or result.get("date")!=prior.get("date"):
        return None
    if result.get("engine")!="unrestricted-g0-g10" or result.get("stage")!="projected" or not result.get("pregame"):
        return None
    if not result.get("run_id") or not result.get("input_sha256") or not result.get("native_artifact_receipt"):
        return None
    if not result.get("goal_scorer_dna_receipt",{}).get("evaluated"):
        return None
    try:
        if not instant(prior["as_of"])<instant(result["as_of"])<=issued: return None
        oldgames={str(g["game_id"]):g["start_utc"] for g in prior["games"]}
        freshgames={str(g["game_id"]):g["start_utc"] for g in result["games"]}
        if not freshgames or any(oldgames.get(g)!=start for g,start in freshgames.items()): return None
        oldcore=prior["core"]
        if len(oldcore) not in (2,3) or len({ident(p)[0] for p in oldcore})!=len(oldcore):return None
        capture=result["official_input_capture"]
        if set(map(str,capture["scheduled_game_ids"]))!=set(freshgames):return None
        frozen=set(map(str,capture.get("frozen_game_ids",[])))
        if frozen&set(freshgames) or frozen|set(freshgames)!=set(oldgames):return None
        traces=result["gate_trace"]
        g0={str(r["game_id"]):r for r in traces["G0"]["records"] if r.get("attacking_side")}
        g1={str(r["game_id"]):r for r in traces["G1"]["records"] if r.get("complete")}
        g8={ident(r) for r in traces["G8"]["records"] if r.get("advanced") is True}
        decisions=traces["G9"]["records"][0]["five_approaches"]["matchup_decisions"]
        if len({str(d["game_id"]) for d in decisions})!=len(decisions):return None
        decision_map={str(d["game_id"]):d for d in decisions}
        lineups={str(r["game_id"]):r for r in capture["lineup_source_receipts"]}
        old_lineups={str(r["game_id"]):r for r in prior.get("official_input_capture",{}).get("lineup_source_receipts",[])}
        evaluated={ident(p):p for p in result["evaluated"]}
        core=deepcopy(oldcore); changes=[]
        for idx,old in enumerate(oldcore):
            gid,pid=ident(old)
            if gid not in freshgames:continue
            lineup=lineups.get(gid,{})
            receipt=lineup.get("official_playing_roster_receipt") or {}
            if (receipt.get("game_id")!=gid or receipt.get("date")!=result["date"]
                    or receipt.get("status")!="OFFICIAL_DRESSED_COMPLETE"
                    or not re.fullmatch(r"[0-9a-f]{64}",receipt.get("source_sha256",""))
                    or not re.fullmatch(r"https://www\.nhl\.com/scores/htmlreports/[0-9]{8}/RO"+gid[-6:]+r"\.HTM",receipt.get("source",""))):
                continue
            raw=base64.b64decode(receipt.get("source_payload_base64",""),validate=True)
            if not raw or hashlib.sha256(raw).hexdigest()!=receipt["source_sha256"]:return None
            if not instant(prior["as_of"])<instant(receipt["observed_at"])<=instant(result["as_of"]):continue
            teams=receipt["teams"]
            if set(teams)!={lineup["home_team"],lineup["away_team"]}:return None
            if any(len(set(t["dressed_skater_ids"]))!=18 or len(set(t["dressed_goalie_ids"]))!=2 for t in teams.values()):return None
            old_team=str(old["team"])
            if old_team not in teams:return None
            # A complete official roster excludes a scratched leg. A newly
            # confirmed starter can also invalidate an existing G0 matchup.
            scratched=pid not in set(map(str,teams[old_team]["dressed_skater_ids"]))
            goalie_changes=[]
            old_lineup=old_lineups.get(gid,{})
            for side in ("away","home"):
                target_team=lineup.get(side+"_team")
                if target_team not in teams:continue
                previous=old_lineup.get(side+"_goalie")
                if previous is None and target_team!=old_team:previous=old.get("goalie")
                fresh=lineup.get(side+"_goalie")
                if not previous or not fresh or str(previous)==str(fresh):continue
                q=(lineup.get("goalie_confirmation_receipts") or {}).get(target_team,{})
                if (str(q.get("game_id"))!=gid or q.get("date")!=result["date"]
                    or q.get("team")!=target_team or str(q.get("goalie_id"))!=str(fresh)
                    or q.get("status")!="CONFIRMED" or lineup.get(side+"_goalie_status")!="CONFIRMED"
                    or q.get("source") not in ("https://www.rotowire.com/hockey/nhl-lineups.php",
                                               "https://www.rotowire.com/hockey/nhl-lineups.php?date=tomorrow")
                    or not re.fullmatch(r"[0-9a-f]{64}",q.get("source_sha256",""))
                    or str(fresh) not in set(map(str,teams[target_team]["dressed_goalie_ids"]))):
                    continue
                if not instant(prior["as_of"])<instant(q["observed_at"])<=instant(result["as_of"]):continue
                if instant(q["observed_at"])>=instant(freshgames[gid]):continue
                goalie_changes.append({"team":target_team,"issued_goalie_id":str(previous),
                                       "confirmed_goalie_id":str(fresh),"confirmation":deepcopy(q)})
            if not scratched and not goalie_changes:continue
            if issued>=instant(freshgames[gid]):return None
            # Do not silently replace a second scratched leg after its game starts.
            if gid not in g0 or gid not in g1 or gid not in decision_map:return None
            if any(x.get("gate") in ("G0","G1","G2","G3","G4","G5","G6","G7","G8")
                   and x.get("game_id") in (None,gid) for x in result.get("blocking_errors",[])):return None
            decision=decision_map[gid]
            if len(decision.get("leaders",[]))!=1:return None
            new_id=str(decision["leaders"][0]); new=evaluated.get((gid,new_id))
            if not new or (gid,new_id) not in g8 or (scratched and new_id==pid):return None
            team=str(new["team"])
            if team not in teams or new_id not in teams[team]["dressed_skater_ids"]:return None
            if set(map(str,g1[gid]["eligible_player_ids"]))!=set(map(str,teams[team]["dressed_skater_ids"])):return None
            if g1[gid]["team"]!=team or not new.get("pool_complete"):return None
            if str(g0[gid]["target_goalie"])!=str(new["goalie"]):return None
            if goalie_changes:
                opposing_side="home" if lineup["away_team"]==team else "away"
                if str(lineup.get(opposing_side+"_goalie"))!=str(new["goalie"]):return None
            core[idx]=deepcopy(new)
            changes.append({"game_id":gid,"original_player_id":pid,"replacement_player_id":new_id,
                            "reason":("issued player absent from complete official pregame playing roster" if scratched else
                                      "confirmed starter changed; exact native G0–G9 re-evaluated"),
                            "confirmed_goalie_changes":goalie_changes,
                            "official_roster":{k:deepcopy(v) for k,v in receipt.items() if k!="source_payload_base64"},"native_g9_matchup_decision":deepcopy(decision)})
        if not changes:return None
        if len({ident(p)[1] for p in core})!=len(core):return None
    except (KeyError,TypeError,ValueError,AttributeError):
        return None
    revision=deepcopy(prior)
    revision.pop("grade",None)
    revision.pop("full_result",None)
    revision["core"]=core
    # Keep the newest receipts for the corrected games and prior receipts
    # for frozen/unaffected games. A subsequent refresh compares against
    # the revised card, not the original starter.
    affected={x["game_id"] for x in changes}
    original_capture=deepcopy(prior.get("official_input_capture") or {})
    original_capture["lineup_source_receipts"]=[deepcopy(r) for r in original_capture.get("lineup_source_receipts", []) if str(r.get("game_id")) not in affected]+[deepcopy(r) for r in capture["lineup_source_receipts"] if str(r.get("game_id")) in affected]
    revision["official_input_capture"]=original_capture
    # The previous card's full trace remains exact in card-history. This
    # composite card explicitly records only the new per-game native result
    # and does not pretend a second whole slate was run after a puck dropped.
    affected={x["game_id"] for x in changes}
    rev_source=result["run_id"]
    serial={"prior":prior["run_id"],"native":rev_source,"changes":[(x["game_id"],x["original_player_id"],x["replacement_player_id"]) for x in changes]}
    fingerprint=hashlib.sha256(json.dumps(serial,sort_keys=True,separators=(",",":")).encode()).hexdigest()
    revision.update(run_id=f'{prior["date"]}.roster-revision.{fingerprint[:24]}',
                    as_of=result["as_of"],publishedAt=issued.isoformat(),verified=True,
                    input_sha256=fingerprint,input_kind="assembled_card_revision",
                    certified=True,pregame=True,revision_scope="affected games before puck; prior legs preserved",
                    source_commit=result.get("source_commit"),source_workflow_run_id=result.get("source_workflow_run_id"),
                    native_artifact_receipt=result["native_artifact_receipt"])
    revision["card_revision"]={"reason":"Official pregame roster or confirmed-goalie correction",
        "prior_run_id":prior["run_id"],"prior_as_of":prior["as_of"],"selection_changed":any(x["original_player_id"]!=x["replacement_player_id"] for x in changes),
        "native_run_id":rev_source,"native_input_sha256":result["input_sha256"],
        "prior_input_sha256":prior.get("input_sha256"),"revision_assembly_sha256":fingerprint,
        "gate_changing_evidence":changes,"preserved_legs":[list(ident(p)) for p in oldcore if ident(p)[0] not in affected],
        "native_artifact_receipt":result["native_artifact_receipt"]}
    for field in ("evaluated","survivors","candidate_pool"):
        revision[field]=[p for p in prior.get(field,[]) if str(p.get("game_id")) not in affected]+[p for p in result.get(field,[]) if str(p.get("game_id")) in affected]
    revision["evaluated_players"]=len(revision.get("evaluated",[]))
    revision["g8_survivor_count"]=len(revision.get("survivors",[]))
    # Separate composite assembly receipt; exact source trace retained in the
    # workflow artifact and original card archive, never rewrite native gate trace.
    revision["revision_gate10"]={"assembled":True,"player_ids":[str(p["player_id"]) for p in core],
        "exact_native_g9_matchup_decisions_preserved":True,"preserved_prior_legs":revision["card_revision"]["preserved_legs"]}
    prior_trace=prior.get("gate_trace",{})
    composite={}
    for i in range(9):
        gate=f"G{i}"
        oldgate=prior_trace.get(gate,{})
        currentgate=result["gate_trace"][gate]
        composite[gate]={"responsibility":currentgate["responsibility"],"records":
            [deepcopy(x) for x in oldgate.get("records",[]) if str(x.get("game_id")) not in affected]+
            [deepcopy(x) for x in currentgate.get("records",[]) if str(x.get("game_id")) in affected],
            "revision_scope":"preserved prior records plus exact affected-game native records"}
    composite["G9"]={"responsibility":"Collective resolution","records":[{
        "selected":[list(ident(p)) for p in core],"resolved":True,
        "revision_scope":"prior card plus unique native matchup decisions; no new collective ranking",
        "native_matchup_decisions":[x["native_g9_matchup_decision"] for x in changes],
        "preserved_prior_legs":revision["card_revision"]["preserved_legs"]}]}
    composite["G10"]={"responsibility":"Core assembly","records":[revision["revision_gate10"]]}
    revision["gate_trace"]=composite
    return revision
