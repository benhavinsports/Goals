"""One-off historical source export for November 19, 2026.

Historical game dates are filtered strictly BEFORE the slate date. Source
retrieval occurs today, and this data MUST be labelled retrospective. No
pregame as-of receipt or locked card is overwritten by this collector.
"""
from __future__ import annotations
import collections
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime,timezone
import gzip,hashlib,json,os,time,urllib.request,zipfile
from pathlib import Path

SLATE='2026-11-19'
SEASON='20262027'
TEAMS='ANA BOS BUF CAR CBJ CGY CHI COL DAL DET EDM FLA LAK MIN MTL NJD NSH NYI NYR OTT PHI PIT SEA SJS STL TBL TOR UTA VAN VGK WPG WSH'.split()
ROOT=Path('historical-source-backfill')
ROOT.mkdir(exist_ok=True)
failed=[]

def fetch(url,attempts=3):
    error=None
    for attempt in range(attempts):
        try:
            request=urllib.request.Request(url,headers={'User-Agent':'NHLScorerHistoricalForensic/1.0','Accept':'application/json,*/*'})
            with urllib.request.urlopen(request,timeout=38) as resp:
                return resp.read()
        except Exception as exc:
            error=exc
            time.sleep(0.5*(attempt+1))
    raise RuntimeError(f"{url}: {type(error).__name__}: {error}")

def schedule(team):
    url=f'https://api-web.nhle.com/v1/club-schedule-season/{team}/{SEASON}'
    d=json.loads(fetch(url))
    rows=[]
    for g in d.get('games',[]):
        gid=str(g.get('id') or '')
        played=str(g.get('gameDate') or '')
        if gid.startswith('202602') and len(gid)==10 and played and played<SLATE and g.get('gameState') in ('FINAL','OFF'):
            rows.append({'id':gid,'date':played,'homeTeamId':g.get('homeTeam',{}).get('id'),'awayTeamId':g.get('awayTeam',{}).get('id'),'homeAbbrev':g.get('homeTeam',{}).get('abbrev'),'awayAbbrev':g.get('awayTeam',{}).get('abbrev')})
    return team,rows

schedule_rows=[]
with ThreadPoolExecutor(max_workers=12) as pool:
    futures={pool.submit(schedule,team):team for team in TEAMS}
    for future in as_completed(futures):
        try:
            team,rows=future.result()
            schedule_rows.extend(rows)
        except Exception as exc:
            failed.append({'team':futures[future],'reason':str(exc)[:250]})
meta={}
for row in schedule_rows:
    gid=row['id']
    if gid in meta and any(meta[gid].get(k)!=row.get(k) for k in ('date','homeTeamId','awayTeamId')):
        raise ValueError(f'Conflicting NHL historical schedule identity {gid}')
    meta[gid]=row
if len(meta)<150:
    raise RuntimeError(f'Incomplete pre-Nov19 historical schedule only {len(meta)} games {failed[:5]}')
print('Verified official historical games:',len(meta),'scheduleFailures:',len(failed),flush=True)

def fetch_game(row):
    gid=row['id'];url=f'https://api-web.nhle.com/v1/gamecenter/{gid}/play-by-play'
    payload=json.loads(fetch(url))
    if str(payload.get('id'))!=gid or payload.get('gameState') not in ('OFF','FINAL'):
        raise ValueError(f'wrong game or nonfinal PBP {gid}')
    out=[]
    for index,p in enumerate(payload.get('plays',[])):
        typ=p.get('typeDescKey')
        if typ not in ('goal','shot-on-goal','missed-shot','blocked-shot'):
            continue
        if (p.get('periodDescriptor') or {}).get('periodType')=='SO':
            continue
        d=p.get('details') or {}
        shooter=d.get('shootingPlayerId') or d.get('scoringPlayerId')
        if shooter is None:
            continue
        out.append({
            'gameId':gid,'date':row['date'],
            'eventId':str(p.get('eventId') if p.get('eventId') is not None else p.get('sortOrder') if p.get('sortOrder') is not None else f'play-index-{index}'),
            'sourceType':'OFFICIAL_NHL_DATED_PBP_SHOT_MECHANISM',
            'shooterId':str(shooter),
            'goalieId':str(d['goalieInNetId']) if d.get('goalieInNetId') else None,
            'type':typ,'shotType':d.get('shotType') or d.get('shotTypeDescKey') or d.get('shotTypeDescription'),
            'period':(p.get('periodDescriptor') or {}).get('number'),
            'timeInPeriod':p.get('timeInPeriod'),
            'situationCode':p.get('situationCode'),
            'x':d.get('xCoord'),'y':d.get('yCoord'),'zone':d.get('zoneCode'),
            'ownerTeamId':str(d['eventOwnerTeamId']) if d.get('eventOwnerTeamId') is not None else None,
            'sourceUrl':url})
    return gid,out
all_events=[]
with ThreadPoolExecutor(max_workers=14) as pool:
    futures={pool.submit(fetch_game,row):row['id'] for row in meta.values()}
    for future in as_completed(futures):
        try:
            gid,rows=future.result()
            all_events.extend(rows)
        except Exception as exc:
            failed.append({'gameId':futures[future],'reason':str(exc)[:250]})
print('NHL historical shot/goal events:',len(all_events),'failures:',len(failed),flush=True)
if len(all_events)<10000:
    raise RuntimeError(f'Insufficient actual pre-Nov19 NHL PBP events: {len(all_events)}')
retrieved=datetime.now(timezone.utc).isoformat()
payload={
    'slateDate':SLATE,'retrievedAt':retrieved,
    'retrospectiveNotContemporaneousPregameEvidence':True,
    'sourceFilter':'NHL FINAL REGULAR SEASON GAMES WITH OFFICIAL GAME DATE BEFORE 2026-11-19',
    'historicalGameMeta':meta,
    'historicalOfficialPbpEvents':all_events,
    'failedFetches':failed,
    'notes':'Goal event ownership requires official credited scorer; rink coords do not indicate goalie mouth contact'}
jsonpath=ROOT/'nhl-20261119-pre-slate-pbp-observed-20261123.json.gz'
with gzip.open(jsonpath,'wt',encoding='utf-8',compresslevel=6) as handle: json.dump(payload,handle,separators=(',',':'))
url='https://peter-tanner.com/moneypuck/downloads/shots_2026.zip'
raw=fetch(url)
with zipfile.ZipFile(__import__('io').BytesIO(raw)) as z:
    names=[n for n in z.namelist() if n.lower().endswith('.csv')]
    if not names: raise RuntimeError('Missing MoneyPuck csv')
    import csv,io
    with z.open(names[0]) as f:
        rdr=csv.DictReader(io.TextIOWrapper(f,encoding='utf-8-sig'))
        # Preserve raw archive, so local downstream applies the official date
        # and player-ID filtering from the historical frozen snapshot.
        entries=sum(1 for _ in rdr)
mp=ROOT/'shots_2026.zip'
mp.write_bytes(raw)
audit={'slate':SLATE,'retrievedAt':retrieved,
       'historicalNhlGames':len(meta),
       'historicalNhlShotEvents':len(all_events),
       'sourceRequestFailures':failed,
       'moneypuckArchiveRows':entries,
       'moneypuckArchiveSha256':hashlib.sha256(raw).hexdigest(),
       'nhlPbpArchiveSha256':hashlib.sha256(jsonpath.read_bytes()).hexdigest(),
       'retrievedAfterHistoricalPuckDrop':True,
       'historicalEventsLimitedToGameDateBeforeSlate':True,
       'noRetroactiveClaimOfOriginalSourceAvailability':True}
(ROOT/'retrieval-manifest.json').write_text(json.dumps(audit,indent=2))
print(json.dumps({k:v for k,v in audit.items() if k!='sourceRequestFailures'},indent=2),flush=True)
