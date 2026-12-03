"""Reconcile official scorer/assist player IDs into historical NHL goal events.

NO guess from goal totals. This is a research-only provenance join, not
selection, G10.5 override, retroactive original pregame evidence or grading.
"""
from __future__ import annotations
import gzip
import hashlib
import json
import sys
from pathlib import Path
from urllib.parse import urlsplit


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def checked_goal_actor_merge(old_events, new_goals, slate_date):
    """Immutable join on NHL official gameId+eventId, scorer and historical date.

    Returns a NEW event list and exact audit; never mutates old events.
    A source mismatch is not a new scorer. An unavailable assist is unknown.
    """
    if not isinstance(old_events, list) or not isinstance(new_goals, list):
        raise ValueError("Expected independent NHL source event arrays")
    source = {}
    for row in new_goals:
        if row.get("type") != "goal":
            raise ValueError("Actor source must contain only goal events")
        game, event = str(row.get("gameId") or ""), str(row.get("eventId") or "")
        day = row.get("date")
        if not (game.startswith("202602") and len(game)==10
                and event and isinstance(day, str) and day < slate_date
                and row.get("sourceType") == "OFFICIAL_NHL_DATED_PBP_SHOT_MECHANISM"):
            raise ValueError("Undated, out-of-slate or non-NHL goal actor")
        src = row.get("sourceUrl")
        path = urlsplit(src) if isinstance(src, str) else None
        if (not path or path.scheme != "https" or path.netloc!="api-web.nhle.com"
                or path.path != f"/v1/gamecenter/{game}/play-by-play"):
            raise ValueError("Goal actor did not come from expected official PBP")
        scorer=str(row.get("scorerPlayerId") or "")
        if not scorer or scorer!=str(row.get("shooterId")):
            raise ValueError("Credited scorer must equal official attributed shooter")
        actors=[str(a) for a in (row.get("assist1PlayerId"),row.get("assist2PlayerId"))
                if a is not None]
        if len(set(actors))!=len(actors) or scorer in actors:
            raise ValueError("Duplicated or self-credited goal actors")
        key=(game,event)
        if key in source:
            raise ValueError(f"Duplicate new NHL goal actor {key}")
        source[key]=row

    reconstructed=[]
    seen=set()
    missing=[];conflicts=[];enriched=0
    for old in old_events:
        event=dict(old)
        if event.get("type")!="goal":
            reconstructed.append(event)
            continue
        key=(str(event.get("gameId")),str(event.get("eventId")))
        if key in seen:
            raise ValueError(f"Duplicate historical goal source event {key}")
        seen.add(key)
        new=source.get(key)
        if not new:
            missing.append(key)
            reconstructed.append(event)
            continue
        wrong=[]
        for old_field,new_field in (
            ("date","date"),("shooterId","scorerPlayerId"),
            ("goalieId","goalieId"),("shotType","shotType"),
            ("situationCode","situationCode")):
            a=event.get(old_field);b=new.get(new_field)
            if a is not None and b is not None and str(a)!=str(b):
                wrong.append(old_field)
        if wrong:
            conflicts.append({"gameId":key[0],"eventId":key[1],
                              "conflictingOfficialFields":wrong})
            reconstructed.append(event)
            continue
        event["scorerPlayerId"]=str(new["scorerPlayerId"])
        event["assist1PlayerId"]=new.get("assist1PlayerId")
        event["assist2PlayerId"]=new.get("assist2PlayerId")
        event["officialGoalActorReconciled"]=True
        event["goalActorSourceUrl"]=new["sourceUrl"]
        event["missingAssistIdsDoNotProveIndependentGoalCreation"]=True
        event["retrospectiveNotOriginalPregameCapture"]=True
        enriched+=1
        reconstructed.append(event)
    extra=sorted(set(source)-seen)
    audit={
        "historicalGoalEvents":len(seen),
        "independentNhlActorEvents":len(source),
        "sourceJoinedGoalEvents":enriched,
        "historicalGoalsMissingActorSource":len(missing),
        "officialActorFieldConflicts":len(conflicts),
        "newActorGoalsNotInHistoricalEvents":len(extra),
        "missingExamples":missing[:30],
        "conflictExamples":conflicts[:30],
        "extraExamples":extra[:30],
        "noneOfTheseObservationsDeterminesNextGameScorer":True,
        "noOldEventMutated":True,
    }
    return reconstructed,audit


def run(original, actor_source, destination):
    original=Path(original);actor_source=Path(actor_source);destination=Path(destination)
    with gzip.open(original,"rt",encoding="utf-8") as handle: old=json.load(handle)
    with gzip.open(actor_source,"rt",encoding="utf-8") as handle: new=json.load(handle)
    slate=old.get("slateDate")
    if slate!=new.get("slateDate") or not isinstance(slate,str):
        raise ValueError("Source slates do not match")
    if new.get("retrospectiveNotOriginalPregameCapture") is not True:
        raise ValueError("Historical recovery provenance must be explicit")
    rows,audit=checked_goal_actor_merge(
        old.get("historicalOfficialPbpEvents"),new.get("historicalGoalActorEvents"),slate)
    result={**old,"historicalOfficialPbpEvents":rows,
            "officialGoalActorSourceRetrievedAt":new.get("retrievedAt"),
            "goalActorEvidenceWasNotOriginalPregameFrozenSource":True,
            "goalActorSourceSha256":sha256(actor_source)}
    if destination.resolve()==original.resolve():
        raise ValueError("Never overwrite the original historical source file")
    destination.parent.mkdir(parents=True,exist_ok=True)
    with gzip.open(destination,"wt",encoding="utf-8",compresslevel=6) as f:
        json.dump(result,f,separators=(",",":"))
    output={**audit,"originalSourceSha256":sha256(original),
            "actorSourceSha256":sha256(actor_source),
            "newEnrichedSourceSha256":sha256(destination),
            "historicalGameCutoffExclusive":slate,
            "originalAuthoritativeCoreNotRewritten":True}
    Path(str(destination)+".audit.json").write_text(json.dumps(output,indent=2)+"\n")
    return output


if __name__=="__main__":
    if len(sys.argv)!=4:
        raise SystemExit("usage: python research_merge_official_goal_actors.py ORIGINAL.json.gz ACTORS.json.gz NEW.json.gz")
    print(json.dumps(run(*sys.argv[1:]),indent=2))
