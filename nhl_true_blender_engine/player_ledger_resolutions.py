"""Exact, dated Ledger field resolution adapter. No scoring or selection logic."""
import hashlib
import json
import re
from copy import deepcopy
from urllib.parse import urlsplit
from nhl_true_blender_engine.player_ledger_snapshot_review import FIELDS, key, enrich_live, _instant

def canonical_hash(row):
    return hashlib.sha256(json.dumps(row,sort_keys=True,separators=(',',':')).encode()).hexdigest()

def apply_resolution(row, resolution, dated_index, *, as_of, credited_source=None):
    """Return new active card event only if old claim and replacement both verify.

    An exact prior review remains nested in the active receipt. Re-resolution,
    ambiguous claims, malformed chronology or an unrelated event fail closed.
    """
    k=key(row)
    field=resolution['field']
    if field not in FIELDS or tuple(resolution['key'])!=k:
        return row
    if _instant(as_of)<_instant(resolution['published_at']):
        return row
    event=dated_index.get(k)
    if not event or field not in event['fields']:
        return row
    receipt=event['fields'][field]
    publication=(event.get('review_field_publications') or {}).get(field,event['review_published_at'])
    if publication!=resolution['published_at'] or _instant(publication)>_instant(as_of):
        return row
    if any(row.get(f)!=event.get(f) for f in ('date','period','timeInPeriod','officialShotType')):
        return row
    if any(receipt.get(f)!=resolution.get(f) for f in ('source','source_sha256','review_replay_sha256','review_replay_seconds')):
        return row
    if receipt.get('value')!=resolution.get('replacement_value') or event.get('nhl_play_by_play_sha256')!=resolution.get('nhl_play_by_play_sha256'):
        return row
    if not all(re.fullmatch(r'[0-9a-f]{64}',resolution.get(f,'') or '') for f in ('prior_review_sha256','source_sha256','review_replay_sha256','nhl_play_by_play_sha256')):
        return row
    seconds=receipt.get('review_replay_seconds')
    if not isinstance(seconds,list) or len(seconds)!=2 or not all(isinstance(n,(int,float)) for n in seconds) or not 0<=seconds[0]<seconds[1]:
        return row
    replay=urlsplit(resolution.get('replay_source',''))
    if replay.scheme!='https' or replay.hostname not in ('nhl.com','www.nhl.com') or replay.username or replay.password or '/video/' not in replay.path:
        return row
    reviews=row.get('field_reviews') or []
    claims=[r for r in reviews if r.get('field')==field]
    conflicts=[r for r in row.get('field_conflicts',[]) if r.get('field')==field]
    if len(claims)!=1 or claims!=conflicts or claims[0].get('resolved') is not False:
        return row
    prior=claims[0]
    if canonical_hash(prior)!=resolution['prior_review_sha256'] or prior.get('register_id')!=resolution.get('prior_review_register'):
        return row
    if prior.get('review',{}).get('nhl_play_by_play_sha256')!=event['nhl_play_by_play_sha256']:
        return row
    # A previously published mirror may already contain the verified value.
    # Revalidate that exact value/source against the original dated receipt;
    # never replace a different source or value.
    existing=row.get(field); existing_source=row.get(FIELDS[field])
    if existing and existing!=receipt['value'] or existing_source and existing_source!=receipt['source']:
        return row
    candidate=deepcopy(row)
    for name in (field,FIELDS[field],field+'PublishedAt'):
        candidate.pop(name,None)
    active={**prior,'status':'source_backed','resolved':True,'resolution_scope':'live',
            'register_id':resolution['register_id'],'as_of':publication,
            'source_variants':{receipt['value']:[receipt['source'],resolution['replay_source']]},
            'note':receipt['observation'],
            'review':{'superseded_original':deepcopy(prior),'dated_resolution':deepcopy(resolution)}}
    candidate['field_reviews']=[active if r==prior else r for r in candidate['field_reviews']]
    open_claims=[r for r in candidate['field_reviews'] if not r['resolved']]
    if open_claims:candidate['field_conflicts']=open_claims
    else:candidate.pop('field_conflicts',None)
    candidate['field_review_status']='open_conflict' if open_claims else 'resolved'
    # Let the existing exact credited-goal loader validate the replacement. If it
    # refuses, retain the original conflict. Never resolve metadata independently.
    enrich_live(candidate,{k:{**event,'fields':{field:receipt}}},credited_source=credited_source)
    if (candidate.get(field)!=receipt['value'] or candidate.get(FIELDS[field])!=receipt['source']
            or candidate.get(field+'PublishedAt')!=publication):
        return row
    return candidate

def restore_prior_reviews(row, cutoff):
    """Restore the historical disagreement on a dated read before the resolution."""
    reviews=row.get('field_reviews') or []
    next_reviews=[]
    for r in reviews:
        original=r.get('review',{}).get('superseded_original')
        resolution=r.get('review',{}).get('dated_resolution')
        if original and resolution and _instant(cutoff)<_instant(resolution['published_at']):
            if canonical_hash(original)!=resolution['prior_review_sha256']:
                raise ValueError('Mismatched archived prior review')
            next_reviews.append(original)
        else:next_reviews.append(r)
    if next_reviews==reviews:return row
    out=dict(row,field_reviews=next_reviews)
    conflicts=[r for r in next_reviews if not r['resolved']]
    if conflicts:out['field_conflicts']=conflicts
    else:out.pop('field_conflicts',None)
    out['field_review_status']='open_conflict' if conflicts else 'resolved'
    return out

def load_resolutions(path=None, *, as_of):
    from pathlib import Path
    if path is None:
        path=Path(__file__).resolve().parents[1]/'data'/'ledger-dated-field-resolutions.json'
    if not path.exists():return []
    data=json.loads(path.read_bytes())
    if data.get('schema_version')!=1 or data.get('season')!='20262027':
        raise ValueError('Invalid dated-resolution register')
    rows=[]; seen=set()
    for r in data['resolutions']:
        identity=(*r['key'],r['field'])
        if identity in seen:raise ValueError('Duplicate dated-resolution field')
        seen.add(identity)
        if _instant(r['published_at'])<=_instant(as_of):rows.append(r)
    return rows

def active_summary(summary, applied):
    """Keep original frozen register summaries as evidence, report active counts."""
    if not applied:return summary
    out=deepcopy(summary)
    out['original_registers']=deepcopy(out['registers'])
    out['original_by_scope']=deepcopy(out['by_scope'])
    out['dated_resolutions']=[]
    for resolution,prior in applied:
        out['open']-=1;out['resolved']+=1
        out['by_status'][prior['status']]-=1
        out['by_status']['source_backed']=out['by_status'].get('source_backed',0)+1
        scope=out['by_scope'][prior['scope']]
        scope['open']-=1;scope['resolved']+=1
        register=next(r for r in out['registers'] if r['register_id']==prior['register_id'])
        register['open']-=1;register['resolved']+=1
        register['by_status'][prior['status']]-=1
        register['by_status']['source_backed']=register['by_status'].get('source_backed',0)+1
        out['as_of']=max(out['as_of'],resolution['published_at'],key=_instant)
        out['dated_resolutions'].append(resolution)
    return out

def apply_to_groups(groups, resolutions, dated_index, summary, *, as_of):
    """Verify four complete mirrors before changing any active card view."""
    applied=[]
    for r in resolutions:
        k=tuple(r['key']); changes=[]
        for kind,pid in (('skaters',k[2]),('goalies',k[3])):
            card=groups.get(kind,{}).get(pid,{})
            for view in ('official_goal_events','joined_goal_events'):
                rows=card.get(view,[])
                indices=[i for i,row in enumerate(rows) if key(row)==k]
                if len(indices)!=1:raise ValueError('Dated resolution missing exact card mirror')
                i=indices[0]
                new=apply_resolution(rows[i],r,dated_index,as_of=as_of)
                if new is rows[i]:raise ValueError('Dated resolution failed exact source/claim guard')
                changes.append((card,rows,i,new))
        prior=next(v for v in changes[0][1][changes[0][2]]['field_reviews'] if v['field']==r['field'])
        for card,rows,i,new in changes:
            rows[i]=new
        for card in (changes[0][0],changes[2][0]):
            coverage=card['field_coverage']
            rows=card['joined_goal_events']
            coverage['open_field_conflicts']=sum(len(v.get('field_conflicts',[])) for v in rows)
            coverage['documented_archetype_events']=sum(bool(v.get('shooterArchetype') and v.get('shooterArchetypeSource')) for v in rows)
            coverage['documented_finishing_events']=sum(bool(v.get('finishingAction')) for v in rows)
            coverage['documented_net_entry_events']=sum(bool(v.get('goalieTarget')) for v in rows)
        applied.append((r,prior))
    return active_summary(summary,applied)
