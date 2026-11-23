"""Recover actual NHL goal-scorer and assist actors from pre-slate historical games.
Research-only: never treats retrospective retrieval time as contemporaneous freeze.
"""
import concurrent.futures as futures,datetime,gzip,hashlib,json,time,urllib.request
from pathlib import Path
CUT='2026-11-19'
TEAMS='ANA BOS BUF CAR CBJ CGY CHI COL DAL DET EDM FLA LAK MIN MTL NJD NSH NYI NYR OTT PHI PIT SEA SJS STL TBL TOR UTA VAN VGK WPG WSH'.split()
BASE='https://api-web.nhle.com/v1/'
def get(path):
    uri=BASE+path
    err=None
    for retry in range(3):
        try:
            with urllib.request.urlopen(urllib.request.Request(uri,headers={'User-Agent':'NHL-Scorer-Chain-Forensic/1.0'}),timeout=40) as r:
                return json.load(r)
        except Exception as e:
            err=e
            time.sleep(retry+0.4)
    raise RuntimeError(str(err))
def schedule(team):
    s=get(f'club-schedule-season/{team}/20262027')
    return [(str(g['id']),g['gameDate']) for g in s['games']
            if str(g.get('id','')).startswith('202602') and
            g.get('gameDate','9999')<CUT and g.get('gameState') in ('OFF','FINAL')]
def game_goals(item):
    gid,day=item
    game=get(f'gamecenter/{gid}/play-by-play')
    if str(game.get('id'))!=gid or game.get('gameDate')!=day or game.get('gameState') not in ('OFF','FINAL'):
        raise ValueError('Official game identity/date/state mismatch')
    events=[]
    for play in game.get('plays',[]):
        if play.get('typeDescKey')!='goal' or (play.get('periodDescriptor') or {}).get('periodType')=='SO':
            continue
        d=play.get('details') or {}
        scorer=d.get('scoringPlayerId')
        if scorer is None:raise ValueError(f'Missing credited goal scorer {gid}')
        a=[str(d[k]) for k in ('assist1PlayerId','assist2PlayerId') if d.get(k) is not None]
        if len(a)!=len(set(a)) or str(scorer) in a:raise ValueError(f'Contradictory scorer/assister identity {gid}')
        eid=play.get('eventId') if play.get('eventId') is not None else play.get('sortOrder')
        if eid is None:raise ValueError('Goal event source ID missing')
        events.append({'gameId':gid,'date':day,'eventId':str(eid),
            'sourceUrl':BASE+f'gamecenter/{gid}/play-by-play',
            'scorerId':str(scorer),'assist1PlayerId':str(d['assist1PlayerId']) if d.get('assist1PlayerId') is not None else None,
            'assist2PlayerId':str(d['assist2PlayerId']) if d.get('assist2PlayerId') is not None else None,
            'goalieId':str(d['goalieInNetId']) if d.get('goalieInNetId') is not None else None,
            'shotType':d.get('shotType') or d.get('shotTypeDescKey'),
            'xCoord':d.get('xCoord'),'yCoord':d.get('yCoord'),
            'situationCode':play.get('situationCode'),
            'eventOwnerTeamId':str(d['eventOwnerTeamId']) if d.get('eventOwnerTeamId') is not None else None})
    return events
seen=set();errors=[]
with futures.ThreadPoolExecutor(max_workers=12) as pool:
    fs={pool.submit(schedule,t):t for t in TEAMS}
    for f in futures.as_completed(fs):
        try: seen.update(f.result())
        except Exception as exc: errors.append((fs[f],str(exc)))
assert len(seen)>300,(len(seen),errors)
goals=[]
with futures.ThreadPoolExecutor(max_workers=16) as pool:
    fs={pool.submit(game_goals,g):g for g in seen}
    for f in futures.as_completed(fs):
        try:goals.extend(f.result())
        except Exception as exc:errors.append((fs[f][0],str(exc)))
assert not errors,errors[:10]
goals.sort(key=lambda g:(g['date'],g['gameId'],g['eventId']))
assert len({(g['gameId'],g['eventId']) for g in goals})==len(goals)
assert all(g['date']<CUT for g in goals)
payload={'slateDate':CUT,'retrievedAt':datetime.datetime.now(datetime.timezone.utc).isoformat(),
         'retrospectiveNotHistoricalPregameFreeze':True,
         'pastOfficialGameCount':len(seen),'goalEventCount':len(goals),
         'scorerAndAssistIdsVerbatimFromNhlPbp':True,
         'anatomicalGoalMouthWeaknessNotInferred':True,
         'goals':goals}
out=Path('research/nov19_historical_scorer_assist_actor_events.json.gz')
with gzip.open(out,'wt',encoding='utf8',compresslevel=7) as f:json.dump(payload,f,separators=(',',':'))
print(json.dumps({'historicalGames':len(seen),'officialGoals':len(goals),
                  'goalsWith1Assist':sum(g['assist1PlayerId'] is not None for g in goals),
                  'goalsWith2Assists':sum(g['assist2PlayerId'] is not None for g in goals),
                  'retrievedAt':payload['retrievedAt'],'archiveSha256':hashlib.sha256(out.read_bytes()).hexdigest()},indent=2))
