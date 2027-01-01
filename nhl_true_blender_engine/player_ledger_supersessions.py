"""Dated source ownership corrections; never rewrite credited goal identity."""
import json,re
from pathlib import Path
from datetime import datetime,timezone
from urllib.parse import urlsplit
from .player_ledger_clips import clip_id
from .player_ledger_snapshot_review import key, FIELDS
ROOT=Path(__file__).resolve().parents[1]/"data"
def instant(v):
    t=datetime.fromisoformat(v.replace("Z","+00:00"))
    if t.tzinfo is None:raise ValueError("Dated correction requires timezone")
    return t
def source_key(v):
    if not v:return None
    p=urlsplit(v)
    if p.scheme!="https" or p.username or p.password:return None
    if p.hostname in ("www.nhl.com","nhl.com") and clip_id(v):return ("nhl-clip",clip_id(v))
    return (p.hostname.removeprefix("www.") if p.hostname else None,p.path,p.query)
def load_corrections(directory=ROOT,as_of=None):
    cutoff=instant(as_of) if isinstance(as_of,str) else as_of or datetime.now(timezone.utc)
    out={}
    for path in sorted(directory.glob("ledger-reviewed-live-corrections-*.json")):
        d=json.loads(path.read_bytes())
        if d.get("schema_version")!=1 or d.get("season")!="20262027":raise ValueError("Invalid correction scope")
        stamp=d["snapshot_as_of"]
        if instant(stamp)>cutoff:continue
        for row in d["events"]:
            k=key(row)
            if not all(k) or not k[0].startswith("202602") or k in out:raise ValueError(f"Duplicate or invalid correction identity {k}")
            seen=set()
            for rec in row["corrections"]:
                f=rec["field"]
                if (f not in ("finishingAction","edgeArea") or f in seen or not rec["prior_value"] or
                    not rec["prior_sources"] or not all(source_key(s) for s in rec["prior_sources"]) or
                    not clip_id(rec["source"]) or source_key(rec["source"])[0]!="nhl-clip" or
                    not rec["observation"] or any(not re.fullmatch("[0-9a-f]{64}",rec.get(x) or "") for x in ("pbp_sha256","recap_sha256","clip_description_sha256")) or
                    instant(rec["observed_at"])>instant(stamp)):
                    raise ValueError(f"Invalid exact source correction {k}/{f}")
                if f=="edgeArea" and not re.fullmatch("[0-9a-f]{64}",rec.get("replay_sha256") or ""):raise ValueError("Lane correction requires replay proof")
                followup=rec.get("later_withdrawal")
                if followup is not None:
                    # A later-reviewed withdrawal may revoke only a specific
                    # newly introduced conflicting claim. Preserve the older
                    # correction exactly in historical reads.
                    if (f!="finishingAction" or rec["replacement"] is not None
                        or not followup.get("prior_value") or followup["prior_value"]==rec["prior_value"]
                        or not followup.get("prior_sources") or not all(source_key(v) for v in followup["prior_sources"])
                        or {source_key(v) for v in followup["prior_sources"]} & {source_key(v) for v in rec["prior_sources"]}
                        or not re.fullmatch("[0-9a-f]{64}",followup.get("source_sha256") or "")
                        or not followup.get("observation")
                        or not instant(stamp)<instant(followup["published_at"])
                        or not instant(followup["observed_at"])<=instant(followup["published_at"])):
                        raise ValueError(f"Invalid later source withdrawal {k}/{f}")
                    receipt=followup.get("prior_receipt") or {}
                    if (receipt.get("value")!=followup["prior_value"]
                        or receipt.get("source") not in followup["prior_sources"]
                        or receipt.get("source_sha256")!=followup["source_sha256"]):
                        raise ValueError(f"Later withdrawal does not match exact prior receipt {k}/{f}")
                    if instant(followup["published_at"])>cutoff:
                        rec.pop("later_withdrawal")
                seen.add(f)
            out[k]={**row,"published_at":stamp}
    return out

def apply_corrections(row,index,*,scouting=False,credited_source=None):
    review=index.get(key(row))
    if not review or row.get("date")!=review["date"]:return row
    if row.get("emptyNet") is True:return row
    if not scouting:
        if (row.get("period")!=review["period"] or
            (row.get("timeInPeriod") or row.get("time_in_period"))!=review["timeInPeriod"] or
            row.get("officialShotType")!=review["officialShotType"] or
            (row.get("official_source") or credited_source or row.get("source"))!=f'https://api-web.nhle.com/v1/gamecenter/{review["gameId"]}/play-by-play'):
            return row
        clip=row.get("clip") or row.get("highlight_url") or row.get("replay_url")
        if clip_id(clip) != clip_id(review["corrections"][0]["source"]):return row
    for rec in review["corrections"]:
        f=rec["field"];src=FIELDS[f];prev=row.get(f);replacement=rec["replacement"]
        # Do not suppress independent unresolved conflicts or replace a new,
        # separately evidenced value. Only the audited old source is withdrawn.
        if any(x.get("field")==f and x.get("resolved") is not True for x in [*(row.get("field_reviews") or []),*(row.get("field_conflicts") or [])]):
            continue
        prior_sources={source_key(s) for s in rec["prior_sources"]}
        existing_src=row.get(src) or (row.get("ledger_evidence_sources") or {}).get(f) or (row.get("saved_ledger_annotation_sources") or {}).get(f) or row.get("annotation_source") or row.get("source")
        publication=review["published_at"]
        followup=rec.get("later_withdrawal")
        if followup:
            prior_marker=(row.get("ledgerFieldSupersessions") or {}).get(f) or {}
            if (prev in (None,"") and prior_marker.get("published_at")==followup["published_at"]
                and prior_marker.get("prior_value")==followup["prior_value"]):
                continue  # idempotent later withdrawal, do not revive old stamp
            if prev==followup["prior_value"] and source_key(existing_src) in {source_key(s) for s in followup["prior_sources"]}:
                # Withdraw only the identified later claim; retain older
                # correction as nested audit history, never change raw shot.
                previous={k:rec[k] for k in ("prior_value","prior_sources","replacement","source","observation")}
                previous["published_at"]=publication
                rec={**rec,**{k:followup[k] for k in ("prior_value","prior_sources","observation")},
                     "earlier_withdrawal":previous}
                publication=followup["published_at"]
                prior_sources={source_key(s) for s in rec["prior_sources"]}
        if prev not in (None,""):
            if prev==replacement and source_key(existing_src)==source_key(rec["source"]) and row.get(f+"PublishedAt"):
                continue
            if prev!=rec["prior_value"] or source_key(existing_src) not in prior_sources:
                continue
        if replacement:
            row[f]=replacement;row[src]=rec["source"]
        else:
            row.pop(f,None);row.pop(src,None)
        row[f+"PublishedAt"]=publication
        row["ledgerFieldSupersessions"]={**(row.get("ledgerFieldSupersessions") or {}), f:{
            "prior_value":rec["prior_value"],"prior_sources":rec["prior_sources"],"replacement":replacement,
            "source":rec["source"],"published_at":publication,"observation":rec["observation"],
            **({"earlier_withdrawal":rec["earlier_withdrawal"]} if rec.get("earlier_withdrawal") else {})}}
        # Preserve generic source and NHL shot label. Only remove/replace
        # aliases that are literally the superseded field.
        for alias in (("finishing_action",) if f=="finishingAction" else ("edge_area","target_lane")):
            if row.get(alias)==rec["prior_value"]:
                if replacement:row[alias]=replacement
                else:row.pop(alias,None)
        if f=="edgeArea" and source_key(row.get("edge_area_source")) in prior_sources:
            if replacement:row["edge_area_source"]=rec["source"]
            else:row.pop("edge_area_source",None)
        for evidence_key in ("ledger_evidence_sources","saved_ledger_annotation_sources"):
            if f in (row.get(evidence_key) or {}):
                row[evidence_key]=dict(row[evidence_key])
                if replacement:row[evidence_key][f]=rec["source"]
                else:row[evidence_key].pop(f,None)
    return row

def apply_scouting_corrections(scouting,index):
    for role,view,i in (("skaters","goals",2),("goalies","concessions",3)):
        for pid,card in scouting.get(role,{}).items():
            for row in card.get(view,[]):
                if key(row)[i]==str(pid):
                    apply_corrections(row,index,scouting=True)
    return scouting


def apply_permanent_corrections(permanent,index):
    """Reconcile exact legacy profile aliases in the *compiled copy*, never seeds."""
    for group,view,i in (("skaters","goal_events",2),("goalies","hand_position_concession_events",3)):
        for pid,card in permanent.get(group,{}).items():
            updated=[]
            for original in card.get(view,[]):
                aliases=(("gameId","game_id"),("eventId","event_id"),("shooterId","shooter_id"),("goalieId","goalie_id"))
                k=tuple(str(original.get(a) or original.get(b) or "") for a,b in aliases)
                if k[i]!=str(pid) or k not in index:
                    updated.append(original);continue
                row={**original,**{a:v for (a,_),v in zip(aliases,k)}}
                for rec in index[k]["corrections"]:
                    f=rec["field"];src=FIELDS[f]
                    if not row.get(f):
                        alias="finishing_action" if f=="finishingAction" else "target_lane"
                        if row.get(alias):row[f]=row[alias]
                    if not row.get(src) and f=="edgeArea" and row.get("edge_area_source"):
                        row[src]=row["edge_area_source"]
                apply_corrections(row,index,scouting=True)
                copy=dict(original)
                for rec in index[k]["corrections"]:
                    f=rec["field"]
                    if f not in row.get("ledgerFieldSupersessions",{}):
                        continue
                    for name in (f,FIELDS[f],f+"PublishedAt","finishing_action" if f=="finishingAction" else "target_lane","edge_area","edge_area_source"):
                        if name in ("edge_area","edge_area_source") and f!="edgeArea":continue
                        if name in row:copy[name]=row[name]
                        elif name in copy:copy.pop(name)
                    if rec["replacement"]:
                        copy["finishing_action" if f=="finishingAction" else "target_lane"]=rec["replacement"]
                    copy["ledgerFieldSupersessions"]=row["ledgerFieldSupersessions"]
                updated.append(copy)
            if view in card:card[view]=updated
    return permanent
