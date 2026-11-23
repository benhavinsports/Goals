"""Merge independently sourced snapshots into NHL's official roster without inventing data.

No endpoint accepts a 'selected player' or scores submitted by clients. Imported records
are raw source evidence and the engine alone handles candidate elimination.
"""
import json
from datetime import datetime
from .storage import record_evidence
from .goalie_zones import validate_goal_zone_evidence
from .goalie_baselines import compare_goalie_to_baseline

KINDS = {
 'GOALIE_PROFILE','GOALIE_STARTER','GOALIE_PBP_PEER_CONTEXT','PLAYER_STATUS','PLAYER_RELEASE',
 'PLAYER_DEPLOYMENT','PLAYER_GAME_LOG','PLAYER_GOAL_EVENTS','PLAYER_ZERO_ON_NET_ROUTE',
 'PLAYER_OFFICIAL_GOALS','PLAYER_MARKET','PLAYER_FINISH_CREDIT',
 'PLAYER_SEASON_HISTORY','PLAYER_PRESSURE','PLAYER_RECENT_ORIGIN','PLAYER_SHOT_MECHANISM','PLAYER_MILESTONE','PLAYER_WHO','PLAYER_TRANSFER',
 'PLAYER_CONTRADICTIONS','MATCH_CONTEXT','TEAM_COVERAGE'
}
OFFICIAL_COVERAGE_COMPARISONS=frozenset((
    'RECENT_OPPONENT_SHOT_ORIGIN_SHARES_AGAINST_PEER_MEDIAN',
    'RECENT_OPPONENT_SHOT_ATTEMPT_ORIGIN_RATE_PER_GAME_VS_OTHER_TEAM_MEDIAN',
))

KIND_TO_FIELD={
 'PLAYER_RELEASE':'release','PLAYER_ZERO_ON_NET_ROUTE':'zeroShotOriginProof',
 'PLAYER_DEPLOYMENT':'deployment',
 'PLAYER_GAME_LOG':'gameLog','PLAYER_GOAL_EVENTS':'mappedGoals',
 'PLAYER_OFFICIAL_GOALS':'officialGoalTotal','PLAYER_MARKET':'authenticMarket',
 'PLAYER_FINISH_CREDIT':'finishOwnership','PLAYER_SEASON_HISTORY':'seasonHistory','PLAYER_PRESSURE':'pressure',
 'PLAYER_RECENT_ORIGIN':'recentOrigin',
 'PLAYER_SHOT_MECHANISM':'shotMechanism',
 'PLAYER_MILESTONE':'milestone','PLAYER_WHO':'whoAnomaly',
 'PLAYER_TRANSFER':'transferEvidence','PLAYER_CONTRADICTIONS':'contradictions'
}


def _canonical_deployment_payload(payload):
    """Add canonical aliases for explicitly stated deployment facts.

    Original provider keys/values remain untouched. Only unambiguous wording
    variants are normalized; missing units and ambiguous labels stay missing.
    """
    import re
    data=dict(payload or {})

    def first_present(keys):
        for key in keys:
            value=data.get(key)
            if value is not None and str(value).strip():
                return value
        return None

    # Forward-line terminology: F1, L1, "Line 1", "First Line".
    raw_forward=first_present(("forwardLine","forward_line","lineNumber",
                               "line_number","line","EV","evLine","evenStrengthLine"))
    if raw_forward is not None:
        value=str(raw_forward).strip().casefold()
        match=re.fullmatch(r"(?:f|l|line|forward\s*line)\s*[-#:]?\s*([1-4])",value)
        ordinal={"first":1,"1st":1,"second":2,"2nd":2,
                 "third":3,"3rd":3,"fourth":4,"4th":4}
        if match:
            data["canonicalEV"]=f"F{match.group(1)}"
        elif value in ordinal:
            data["canonicalEV"]=f"F{ordinal[value]}"
        elif value in ("1","2","3","4"):
            data["canonicalEV"]=f"F{value}"

    # Explicit defense-pair terminology remains distinct from forward lines.
    raw_pair=first_present(("defensePair","defense_pair","defensivePair","pairNumber"))
    if raw_pair is not None:
        value=str(raw_pair).strip().casefold()
        match=re.fullmatch(r"(?:d|pair|defense\s*pair)\s*[-#:]?\s*([1-3])",value)
        if match:
            data["canonicalEV"]=f"D{match.group(1)}"
        elif value in ("1","2","3"):
            data["canonicalEV"]=f"D{value}"

    # Power-play wording is normalized only when a unit number is explicit.
    raw_pp=first_present(("powerPlayUnit","power_play_unit","ppUnit",
                          "powerPlayLine","powerplay_unit","PP","pp"))
    if raw_pp is not None:
        value=str(raw_pp).strip().casefold()
        match=re.fullmatch(r"(?:pp|power\s*play|powerplay)(?:\s*(?:unit|line))?\s*[-#:]?\s*([12])",value)
        if match:
            data["canonicalPP"]=int(match.group(1))
        elif value in ("1","2"):
            data["canonicalPP"]=int(value)

    if data.get("canonicalEV") and not data.get("EV"):
        data["EV"]=data["canonicalEV"]
    if data.get("canonicalPP") is not None and data.get("PP") is None:
        data["PP"]=data["canonicalPP"]
    return data


# Shared source vocabulary: preserve every provider's original fields while
# adding only exact, unambiguous aliases consumed by the existing gate engine.
# These are terminology equivalences, not new evidence or gate decisions.
_COMMON_FIELD_ALIASES = {
    "player_id": ("playerId", "nhlPlayerId", "skaterId", "athleteId"),
    "team": ("teamAbbrev", "teamCode", "team_abbreviation"),
    "game_id": ("gameId", "nhlGameId", "matchId"),
    "sourceDate": ("publishedDate", "reportDate", "asOfDate", "gameDate"),
    "sourceUrl": ("url", "source_url", "reportUrl"),
}
_KIND_FIELD_ALIASES = {
    "GOALIE_PROFILE": {
        "weakZones": ("weak_zones", "weakAreas", "vulnerableZones", "goalsAgainstAreas"),
        "strengthZones": ("strength_zones", "strongAreas", "strengthAreas"),
        "sample": ("sampleSize", "goalieSample", "observations"),
        "counterevidence": ("counterEvidence", "baselineComparison", "comparisonBaseline"),
        "goalMouthEvidence": ("goal_mouth_evidence", "shotLocationEvidence", "goalAgainstByLocation"),
        "baselineGoalMouthEvidence": ("baseline_goal_mouth_evidence", "leagueBaselineByLocation"),
    },
    "GOALIE_STARTER": {
        "goalieId": ("goalie_id", "nhlGoalieId", "playerId"),
        "status": ("starterStatus", "goalieStatus", "designation"),
    },
    "PLAYER_DEPLOYMENT": {
        "EV": ("evenStrength", "evenStrengthLine", "forwardLine", "lineAssignment", "line"),
        "PP": ("powerPlay", "powerPlayUnit", "ppUnit", "powerplayUnit"),
        "role": ("deploymentRole", "positionRole", "usage"),
        "status": ("assignmentStatus", "lineupStatus"),
    },
    "PLAYER_GAME_LOG": {
        "appearances": ("games", "gameByGame", "recentGames", "logs"),
        "shotsOnGoal": ("shots", "sog", "shots_on_goal"),
        "goals": ("goalCount", "goalsScored"),
    },
    "PLAYER_RECENT_ORIGIN": {
        "zoneCounts": ("shotOrigins", "shotLocations", "originCounts", "zones"),
        "sampleGameIds": ("gameIds", "sampleGames", "gamesIncluded"),
    },
    "PLAYER_SHOT_MECHANISM": {
        "mechanisms": ("shotTypes", "scoringMechanisms", "shotMechanisms"),
        "release": ("releaseType", "shotRelease", "releaseProfile"),
    },
    "PLAYER_GOAL_EVENTS": {
        "events": ("goals", "goalEvents", "scoringPlays"),
    },
    "PLAYER_OFFICIAL_GOALS": {
        "officialGoalTotal": ("goals", "goalCount", "officialGoals"),
    },
    "PLAYER_FINISH_CREDIT": {
        "finishOwnership": ("goalCredit", "scoringCredit", "finishCredit"),
    },
    "PLAYER_STATUS": {
        "status": ("playerStatus", "availability", "rosterStatus"),
    },
    "MATCH_CONTEXT": {
        "venue": ("rink", "arena", "location"),
        "startUTC": ("startTimeUTC", "gameTimeUTC", "scheduledStart"),
    },
    "TEAM_COVERAGE": {
        "coverage": ("defensiveCoverage", "coverageType", "scheme"),
        "vulnerabilities": ("weaknesses", "defensiveVulnerabilities", "coverageWeaknesses"),
    },
}

def _canonical_rink_zone(value):
    """Normalize exact rink-zone synonyms while keeping left/right distinct."""
    if not isinstance(value,str):
        return value
    key=" ".join(value.casefold().replace("_"," ").replace("-"," ").split())
    aliases={
        "low slot":"LOW_SLOT","slot low":"LOW_SLOT",
        "high slot":"HIGH_SLOT","slot high":"HIGH_SLOT",
        "left circle":"L_CIRCLE","l circle":"L_CIRCLE",
        "left faceoff circle":"L_CIRCLE","left face-off circle":"L_CIRCLE",
        "right circle":"R_CIRCLE","r circle":"R_CIRCLE",
        "right faceoff circle":"R_CIRCLE","right face-off circle":"R_CIRCLE",
        "left point":"L_POINT","l point":"L_POINT",
        "right point":"R_POINT","r point":"R_POINT",
        "net front":"NET_FRONT","front of net":"NET_FRONT",
        "crease":"CREASE","behind net":"BEHIND_NET",
        "point":"POINT","blue line":"POINT",
        "outside left":"OUTSIDE_L","outside l":"OUTSIDE_L",
        "outside right":"OUTSIDE_R","outside r":"OUTSIDE_R",
    }
    return aliases.get(key,value)


def _normalize_zone_mapping(value):
    if not isinstance(value,dict):
        return value
    result={}
    for zone,detail in value.items():
        canonical=_canonical_rink_zone(zone)
        # Never resolve two different source entries by choosing one.
        if canonical in result and result[canonical] != detail:
            return dict(value)
        result[canonical]=detail
    return result


def _canonical_evidence_payload(kind, payload):
    """Canonicalize equivalent provider vocabulary without discarding raw wording."""
    data=dict(payload or {})
    aliases=dict(_COMMON_FIELD_ALIASES)
    aliases.update(_KIND_FIELD_ALIASES.get(kind,{}))
    for canonical,variants in aliases.items():
        if data.get(canonical) is not None and data.get(canonical)!="":
            continue
        for variant in variants:
            value=data.get(variant)
            if value is not None and value!="":
                data[canonical]=value
                break
    if kind=="PLAYER_DEPLOYMENT":
        data=_canonical_deployment_payload(data)

    # Normalize nested fields the original gates actually consume.
    for field in ("zone","shotOrigin","selectedOrigin"):
        if isinstance(data.get(field),str):
            raw=data[field]; canonical=_canonical_rink_zone(raw)
            if canonical!=raw:
                data.setdefault("source"+field[0].upper()+field[1:],raw)
                data[field]=canonical
    for field in ("weakZones","strengthZones","zoneConcessions","zoneCounts"):
        if isinstance(data.get(field),dict):
            normalized=_normalize_zone_mapping(data[field])
            if normalized!=data[field]:
                data.setdefault("source"+field[0].upper()+field[1:],data[field])
                data[field]=normalized
    for field in ("greenWeakZones","redStrongZones","originZones"):
        if isinstance(data.get(field),list):
            data.setdefault("source"+field[0].upper()+field[1:],list(data[field]))
            data[field]=[_canonical_rink_zone(x) for x in data[field]]
    for field in ("allRoutes","routes","byZone"):
        rows=data.get(field)
        if isinstance(rows,list):
            normalized=[]
            for row in rows:
                if not isinstance(row,dict):
                    normalized.append(row); continue
                item=dict(row)
                if isinstance(item.get("zone"),str):
                    item.setdefault("sourceZone",item["zone"])
                    item["zone"]=_canonical_rink_zone(item["zone"])
                normalized.append(item)
            data[field]=normalized
    events=data.get("events")
    if isinstance(events,list):
        normalized=[]
        for row in events:
            if not isinstance(row,dict):
                normalized.append(row); continue
            item=dict(row)
            if isinstance(item.get("originZones"),list):
                item.setdefault("sourceOriginZones",list(item["originZones"]))
                item["originZones"]=[_canonical_rink_zone(x) for x in item["originZones"]]
            normalized.append(item)
        data["events"]=normalized
    return data

def ingest(con, record):
    if record.get('kind') not in KINDS:
        raise ValueError('Unsupported evidence kind: '+str(record.get('kind')))
    record=dict(record)
    original_payload=dict(record.get('payload') or {})
    normalized_payload=_canonical_evidence_payload(record['kind'],original_payload)
    if normalized_payload != original_payload:
        # Semantic normalization changes the stored projection, not the
        # provider's immutable receipt. Version the normalized receipt ID so
        # it cannot collide with an earlier raw-payload receipt restored from
        # the persistent SQLite cache.
        record['evidence_id']=str(record['evidence_id'])+'::semantic-v2'
    record['payload']=normalized_payload
    if record['kind']=='GOALIE_PROFILE':
        data=record.get('payload',{})
        if data.get('goalMouthEvidence') is not None:
            if data.get('baselineGoalMouthEvidence') is None:
                raise ValueError('G0/G3/G5 goal-mouth evidence requires a pooled baseline')
            comparison=compare_goalie_to_baseline(
                data['goalMouthEvidence'],data['baselineGoalMouthEvidence'])
            declared=set(data.get('weakZones',{}))
            proven=set(comparison['weakZones'])
            if declared and not declared.issubset(proven):
                raise ValueError('Declared weakness is not separated from historical baseline')
            data['goalMouthBaselineReview']=comparison
            data['weakZones']={zone:comparison['zones'][zone] for zone in proven}
            data['strengthZones']={zone:comparison['zones'][zone] for zone in comparison['strengthZones']}
            data['sample']=comparison['goalieSample']
            data['counterevidence']={'baseline':comparison['baselineSample'],
                                     'unseparatedZones':[z for z,v in comparison['zones'].items()
                                         if v['status']!='EVIDENCED_RELATIVE_WEAKNESS']}
    if record['kind'] in ('GOALIE_PROFILE','GOALIE_STARTER'):
        if not record['payload'].get('team') or not record.get('game_id'):
            raise ValueError('Goalie source must declare game and owning team')
    if record['kind'].startswith('PLAYER_') and not record.get('player_id'):
        raise ValueError('Player evidence must include stable official player ID')
    return record_evidence(con,record)


def _attach_goalie_profile(prior, wrapper):
    """Attach one coherent goalie profile, never a fieldwise hybrid.

    A partial research result cannot replace a previously sourced complete
    profile. A later equally complete observation may replace it as a unit.
    This does not infer goalie weakness or change the starter's status.
    """
    data=wrapper['data']
    current=prior['data']
    def complete(value):
        return (isinstance(value.get('sample'), dict)
                and value.get('counterevidence') is not None
                and isinstance(value.get('weakZones'), dict)
                and isinstance(value.get('strengthZones'), dict)
                and (value.get('sourceReviewed') is True
                     or value.get('fullySourceComparedAreas', 0)>0
                     or bool(value.get('weakZones'))))
    if current.get('goalieProfileEvidenceId') and complete(current) and not complete(data):
        return False
    # Profile-specific fields are replaced together; never retain old weak
    # zones while applying a new sample or counterevidence denominator.
    profile_keys=('weakZones','strengthZones','sample','counterevidence',
                  'sourceReviewed','fullySourceComparedAreas','sourceClass',
                  'sourceType','evidenceScope','observedAreas','goalMouthEvidence',
                  'baselineGoalMouthEvidence','goalMouthBaselineReview',
                  'historicalPbpSources','historicalSampleAsOf','sourceGameIds')
    for key in profile_keys:
        current.pop(key,None)
    current.update({k:v for k,v in data.items()
                    if k not in ('goalieId','team','status')})
    current['goalieProfileSourceUrl']=wrapper['sourceUrl']
    current['goalieProfileObservedAt']=wrapper['observedAt']
    current['goalieProfileEvidenceId']=wrapper['evidenceId']
    return True


def _same_ev_assignment(left, right):
    """Provider L1 and F1 both denote forward line 1; D1 stays distinct.

    Compare assignment identities without editing immutable source labels.
    Unknown labels receive no inferred equivalence.
    """
    def identity(value):
        if isinstance(value,str) and len(value)==2 and value[0] in ('L','F') and value[1] in '1234':
            return 'F'+value[1]
        return value
    return identity(left)==identity(right)


def _same_sample_loses_detail(kind, old, new):
    """Do not erase dated official observations with a lossy summary of them.

    This is only an identity-preserving attachment rule. A different game
    window, changed measured count, or changed provenance remains a new
    observation; no gate status or completeness flag is manufactured.
    """
    if kind in ('PLAYER_GAME_LOG', 'PLAYER_PRESSURE'):
        before, after = old.get('appearances'), new.get('appearances')
        if not isinstance(before, list) or not before or not isinstance(after, list):
            return False
        def index(rows):
            result = {}
            for row in rows:
                if not isinstance(row, dict):
                    return None
                key = (str(row.get('gameId') or ''), row.get('date'), row.get('sourceUrl'))
                if not all(key) or key in result:
                    return None
                result[key] = row
            return result
        a, b = index(before), index(after)
        if not a or not b or a.keys() != b.keys():
            return False
        lost = False
        for key in a:
            for field in ('shotsOnGoal', 'goals'):
                prior, latest = a[key].get(field), b[key].get(field)
                if latest is not None and latest != prior:
                    return False
                if latest is None and type(prior) is int:
                    lost = True
        return lost
    if kind == 'PLAYER_RECENT_ORIGIN':
        if (old.get('sourceType') != 'OFFICIAL_NHL_DATED_PBP_SHOOTER_ORIGIN'
                or new.get('sourceType') != old.get('sourceType')
                or new.get('scope') != old.get('scope')
                or not old.get('sampleGameIds') or new.get('sampleGameIds')):
            return False
        a, b = old.get('zoneCounts'), new.get('zoneCounts')
        if not isinstance(a, dict) or not a or not isinstance(b, dict) or a.keys() != b.keys():
            return False
        for zone, prior in a.items():
            latest = b[zone]
            if not isinstance(prior, dict) or not isinstance(latest, dict):
                return False
            dated = prior.get('byGame')
            if not isinstance(dated, list) or not dated or latest.get('byGame'):
                return False
            if (any(latest.get(k) != prior.get(k) for k in ('shotsOnGoal', 'ownedGoals'))
                    or set(latest.get('gameIds') or []) != {str(r.get('gameId')) for r in dated}
                    or set(latest.get('sourceUrls') or []) != set(prior.get('sourceUrls') or [])):
                return False
        return True
    return False


def attach(con, snapshot, date, stage):
    """Project/confirmed remain independent. Projected does not become confirmed by reuse."""
    if stage in ('WATCH','CONFIRMED'):
        # Independent projected evidence survives into the confirmed research
        # pass with its ORIGINAL label. New confirmed evidence takes precedence.
        rows=con.execute("SELECT * FROM evidence WHERE slate_date=? AND stage IN ('OFFICIAL','PROJECTED','CONFIRMED') ORDER BY observed_at ASC, rowid ASC",(date,)).fetchall()
    else:
        # PROJECTED is the skater analysis phase, not a command to drop a
        # source-confirmed GOALIE_STARTER or GOALIE_PROFILE. A dated goalie
        # confirmation may coexist with projected skater deployment; preserve
        # its real goalie status without promoting any confirmed player data.
        rows=con.execute(
            """SELECT * FROM evidence WHERE slate_date=?
               AND (stage IN (?, 'OFFICIAL')
                    OR (stage='CONFIRMED' AND kind IN ('GOALIE_STARTER','GOALIE_PROFILE')))
               ORDER BY observed_at ASC, rowid ASC""",(date,stage)).fetchall()
    # A provider's dated starter report is one revisable observation for
    # EACH game/team. Keeping *all* GOALIE_STARTER identities from the same
    # provider's past updates can turn yesterday's or this morning's goalie
    # into a second simultaneously 'CONFIRMED' starter after that provider
    # explicitly names somebody else. That is a data-join defect, not a
    # legitimate competing G0 goalkeeper source.
    #
    # Collapse only older versions of the SAME provider/game/team. Never
    # collapse separate current providers, and preserve tied/latest source
    # records if the same report itself still contains conflicting identities.
    # Full immutable observations remain in the evidence ledger.
    goalie_revisions={}
    for row in rows:
        if row['kind']!='GOALIE_STARTER':
            continue
        starter=json.loads(row['payload'])
        key=(str(row['game_id']),str(starter.get('team') or ''),
             str(row['source_url']))
        goalie_revisions.setdefault(key,[]).append(row)
    latest_goalie_receipt_ids=set()
    for group in goalie_revisions.values():
        observations=[]
        for row in group:
            observed=datetime.fromisoformat(
                row['observed_at'].replace('Z','+00:00'))
            if observed.tzinfo is None or observed.utcoffset() is None:
                raise ValueError('Dated goalie-starter revision has no verified clock')
            observations.append(observed)
        latest=max(observations)
        latest_goalie_receipt_ids.update(
            row['evidence_id'] for row,observed in zip(group,observations)
            if observed==latest)
    rows=[row for row in rows if row['kind']!='GOALIE_STARTER'
          or row['evidence_id'] in latest_goalie_receipt_ids]

    # Re-read each provider's current revision, not every role it reported
    # earlier today. Two CURRENT providers can disagree; one provider updating
    # its own projection is not an independent contradiction forever.
    groups={}
    for row in rows:
        if row['kind']!='PLAYER_DEPLOYMENT':
            continue
        data=json.loads(row['payload'])
        key=(row['game_id'],str(row['player_id']),row['source_url'],data.get('status'))
        groups.setdefault(key,[]).append(row)
    current_ids=set()
    for group in groups.values():
        try:
            clocks=[datetime.fromisoformat(r['observed_at'].replace('Z','+00:00')) for r in group]
            if any(x.tzinfo is None for x in clocks):
                raise ValueError('Unverified source revision clock')
            latest=max(clocks)
            current_ids.update(r['evidence_id'] for r,t in zip(group,clocks) if t==latest)
        except (ValueError,TypeError):
            current_ids.update(r['evidence_id'] for r in group)
    refreshed={(r['game_id'],str(r['player_id'])) for r in rows if r['kind']=='PLAYER_DEPLOYMENT'}
    for game in snapshot['games']:
        for roster in game.get('rosters',{}).values():
            for player in (roster or {}).get('data',{}).get('players',[]):
                if (game['id'],str(player.get('id'))) in refreshed:
                    player.pop('deployment',None)
                    player.pop('deploymentConflict',None)
    rows=[r for r in rows if r['kind']!='PLAYER_DEPLOYMENT' or r['evidence_id'] in current_ids]
    # A goalie profile cannot attach to a starter until the verified starter
    # branch exists. Ordered queries by timestamp alone can silently discard
    # valid earlier scouting whenever the lineup source arrives later.
    # Process identity first, then the independent profile in the same stage.
    rows=sorted(rows,key=lambda row:(0 if row['kind']=='GOALIE_STARTER' else
                   1 if row['kind']=='GOALIE_PROFILE' else 2,
                   {'OFFICIAL':0,'PROJECTED':1,'CONFIRMED':2}.get(row['stage'],0),
                   row['observed_at'], row['rowid'] if 'rowid' in row.keys() else 0))
    refs=[]
    for row in rows:
        kind=row['kind']
        if kind not in KINDS:continue
        # Source vocabulary normalization must be identical when reading
        # legacy archived receipts and freshly ingested source evidence.
        # Do not alter source bytes or infer a new physical scoring region:
        # 'Low Slot', 'low_slot' and 'LOW_SLOT' are the same named area.
        data=_canonical_evidence_payload(kind,json.loads(row['payload']))
        g=next((x for x in snapshot['games'] if x['id']==row['game_id']),None)
        if not g:continue
        wrapper={'sourceUrl':row['source_url'],'observedAt':row['observed_at'],'evidenceId':row['evidence_id'],'data':data}
        if kind=='GOALIE_PBP_PEER_CONTEXT':
            # Same-source PBP goalie peer cohorts are G0 COMPARISON
            # supplements only. Never overwrite the authoritative goalie
            # starter/profile or promote a projected status to confirmed.
            team=data.get('team')
            pid=str(data.get('goalieId') or '')
            if team in (g['away'],g['home']) and pid:
                g.setdefault('goaliePeerContexts',{})[pid]=wrapper
        elif kind in ('GOALIE_PROFILE','GOALIE_STARTER'):
            team=data.get('team')
            if team not in (g['away'],g['home']):continue
            # Keep all probable/confirmed goalie branches rather than overwriting them.
            existing=g['goalies'].setdefault(team,[])
            if kind=='GOALIE_PROFILE':
                # An independent goalie-specific profile belongs to the SAME
                # goalie ID in every valid projected/confirmed starter branch.
                # Preserve each branch's original status and source proof.
                matched=[x for x in existing
                         if x['data'].get('goalieId')==data.get('goalieId')]
                for prior in matched:
                    _attach_goalie_profile(prior,wrapper)
                if matched:refs.append(row['evidence_id'])
                continue
            prior=next((x for x in existing
                        if x['data'].get('goalieId')==data.get('goalieId')
                        and x['data'].get('status')==data.get('status')),None)
            if kind=='GOALIE_PROFILE' and prior is None:
                # The same goalie does not lose an independent vulnerability
                # report when EXPECTED becomes CONFIRMED. Never change the
                # starter-status field based on a profile.
                prior=next((x for x in existing
                            if x['data'].get('goalieId')==data.get('goalieId')),None)
            if prior is None:
                if kind=='GOALIE_PROFILE':
                    # Scouting cannot independently establish who is starting.
                    continue
                existing.append(wrapper)
            elif kind=='GOALIE_STARTER' and data.get('projectedPreferred') is True:
                # Same goalie/expected-status identity existed from another
                # lineup source. Preserve the original source and attach the
                # independent NHL.com projected preference as its own receipt.
                prior['data']['projectedPreferred']=True
                prior['data'].setdefault('projectedPreferenceSources',[])
                if wrapper['sourceUrl'] not in prior['data']['projectedPreferenceSources']:
                    prior['data']['projectedPreferenceSources'].append(wrapper['sourceUrl'])
                source_type=data.get('starterSourceStatus') or data.get('sourceType')
                prior['data'].setdefault('projectedPreferredSourceTypes',[])
                if source_type and source_type not in prior['data']['projectedPreferredSourceTypes']:
                    prior['data']['projectedPreferredSourceTypes'].append(source_type)
                if source_type=='NHL_OFFICIAL_PROJECTED_LINEUP':
                    prior['data'].setdefault('officialProjectedLineupSourceUrls',[])
                    if wrapper['sourceUrl'] not in prior['data']['officialProjectedLineupSourceUrls']:
                        prior['data']['officialProjectedLineupSourceUrls'].append(wrapper['sourceUrl'])
                    if data.get('publishedAsOfSlateDate'):
                        prior['data']['publishedAsOfSlateDate']=data['publishedAsOfSlateDate']
                # Merge separately observed, dated, first-off eyewitness
                # evidence into this SAME official goalie ID only. The
                # starter remains EXPECTED, never auto-confirmed. A stale
                # other-date report cannot defeat source disagreements.
                if (data.get('datedEyewitnessMorningSkateFirstOff') is True
                        and data.get('sourceReportDate')==date
                        and data.get('status')=='EXPECTED'):
                    prior['data']['datedEyewitnessMorningSkateFirstOff']=True
                    prior['data']['sourceReportDate']=date
                    prior['data'].setdefault('morningSkateSourceUrls',[])
                    if wrapper['sourceUrl'] not in prior['data']['morningSkateSourceUrls']:
                        prior['data']['morningSkateSourceUrls'].append(wrapper['sourceUrl'])
            elif kind=='GOALIE_PROFILE':
                # Profile has its own provenance; keep starter source separate.
                # Only a real source-linked profile may provide weakness claims.
                prior['data'].update({k:v for k,v in data.items()
                    if k not in ('goalieId','team','status')})
                prior['data']['goalieProfileSourceUrl']=wrapper['sourceUrl']
                prior['data']['goalieProfileObservedAt']=wrapper['observedAt']
                prior['data']['goalieProfileEvidenceId']=wrapper['evidenceId']
        elif kind=='MATCH_CONTEXT':g['context']=wrapper
        elif kind=='TEAM_COVERAGE':
            if data.get('attackingTeam') in (g['home'],g['away']):
                attack=data['attackingTeam']
                current=g['coverage'].get(attack)
                # A changed, source-backed G9 methodology must replace
                # the older official coverage snapshot. Hard-coding only the
                # previous comparison string silently kept stale red/green
                # zones attached even though the new receipt was persisted.
                is_official=bool(
                    data.get('sourceType')=='OFFICIAL_HISTORICAL_NHL_PLAY_BY_PLAY'
                    or data.get('comparison') in OFFICIAL_COVERAGE_COMPARISONS)
                current_official=bool(current and (
                    current['data'].get('sourceType')=='OFFICIAL_HISTORICAL_NHL_PLAY_BY_PLAY'
                    or current['data'].get('comparison') in OFFICIAL_COVERAGE_COMPARISONS))
                # Independently mapped actual recent NHL allowed shots outrank
                # a MoneyPuck season danger-share aggregate for G9 lane proof.
                if current_official and not is_official:
                    current['data'].setdefault('seasonDangerSupplement',wrapper)
                    continue
                if is_official and current and not current_official:
                    wrapper['data'].setdefault('seasonDangerSupplement',current)
                elif is_official and current and current_official:
                    # Retain the prior source revision for audit while making
                    # the newest official coverage receipt authoritative.
                    wrapper['data'].setdefault('previousCoverageRevision',current)
                g['coverage'][attack]=wrapper
        elif kind.startswith('PLAYER_'):
            pid=str(row['player_id'])
            for team in (g['away'],g['home']):
                roster=g.get('rosters',{}).get(team)
                if not roster:continue
                p=next((p for p in roster['data']['players'] if str(p.get('id'))==pid),None)
                if not p:continue
                if kind=='PLAYER_STATUS':
                    # A projected roster report is not a confirmation.
                    if data.get('status') in ('DRESSED','CONFIRMED','PROJECTED_ACTIVE','OUT','SCRATCHED','INJURED'):
                        # Projected activity cannot overwrite a verified
                        # dressed/confirmed official roster status.
                        prior_status=p.get('availability')
                        if (data['status']=='PROJECTED_ACTIVE' and
                            prior_status in ('DRESSED','CONFIRMED','OUT','SCRATCHED','INJURED')):
                            p.setdefault('availabilityAlternatives',[]).append(wrapper)
                        else:
                            p['availability']=data['status']
                            p['availabilitySource']=wrapper
                else:
                    fld=KIND_TO_FIELD.get(kind)
                    if fld:
                        if kind=='PLAYER_DEPLOYMENT' and p.get(fld):
                            # A later generic projected lineup must never
                            # erase an independently verified confirmed unit.
                            previous=p[fld]
                            prior=previous.get('data',{})
                            if (prior.get('status')=='CONFIRMED' and
                                data.get('status')!='CONFIRMED'):
                                prior.setdefault('projectedAlternatives',[]).append(wrapper)
                                continue
                            if (prior.get('status')=='CONFIRMED' and
                                data.get('status')=='CONFIRMED' and
                                prior.get('EV') and data.get('EV') and
                                prior['EV']!=data['EV']):
                                # Two independently dated confirmed roles
                                # disagree: never silently choose whichever
                                # source arrived last to pass G6.
                                prior.setdefault('conflictingConfirmedAssignments',[]).append(wrapper)
                                p['deploymentConflict']=True
                                continue
                            if (prior.get('status')=='PROJECTED' and
                                data.get('status')=='CONFIRMED'):
                                # A genuine confirmed role supersedes earlier
                                # contradictory PROJECTIONS; a sticky Boolean
                                # must not keep G6 failing after resolution.
                                # Keep the older disagreement for audit.
                                if p.get('deploymentConflict'):
                                    wrapper['data']['supersededProjectedConflict']={
                                        'previousEvidenceId':previous.get('evidenceId'),
                                        'conflictingSourceCount':len(
                                            prior.get('conflictingProjectedAssignments') or [])}
                                p.pop('deploymentConflict',None)
                            # Same-EV independent NHL.com lineup evidence
                            # must not erase separately sourced BTL PP/PK unit
                            # assignments just because the official article
                            # does not publish special teams. Retain the more
                            # complete original receipt as the authority and
                            # preserve the new source as independent EV support.
                            # This is NOT a unit inference or a status upgrade.
                            if (prior.get('status')=='PROJECTED' and
                                data.get('status')=='PROJECTED' and
                                prior.get('EV') and prior.get('EV')==data.get('EV')
                                and (('PP' in prior and prior.get('PP') is not None
                                      and data.get('PP') is None)
                                     or ('PK' in prior and prior.get('PK') is not None
                                         and data.get('PK') is None))):
                                prior.setdefault('corroboratingProjectedEVSources',[]).append(wrapper)
                                continue
                            # Keep contradictory projected assignments visible
                            # rather than silently replacing the earlier one.
                            if (prior.get('status')=='PROJECTED' and
                                data.get('status')=='PROJECTED' and
                                prior.get('EV') and data.get('EV') and
                                not _same_ev_assignment(prior.get('EV'),data.get('EV'))):
                                prior.setdefault('conflictingProjectedAssignments',[]).append(wrapper)
                                p['deploymentConflict']=True
                                continue
                        if p.get(fld) and _same_sample_loses_detail(
                                kind, p[fld].get('data', {}), data):
                            summaries = p[fld]['data'].setdefault('sameSampleSummarySources', [])
                            if not any(s.get('evidenceId') == wrapper.get('evidenceId')
                                       for s in summaries):
                                summaries.append(wrapper)
                            continue
                        if kind=='PLAYER_GOAL_EVENTS' and p.get(fld):
                            # A raw sampled PBP receipt has no independent
                            # boxscore reconciliation. Preserve it for audit
                            # without overwriting a paired, source-verified
                            # boxscore/PBP game-log receipt. These two samples
                            # may cover DIFFERENT fetched games.
                            prior=p[fld]
                            prior_scope=prior.get('data',{}).get('scope')
                            new_scope=data.get('scope')
                            if (prior_scope=='SAMPLED_RECENT_TEAM_GAMES_ONLY' and
                                    new_scope=='SAMPLED_PRE_SLATE_GAMES_ONLY'):
                                prior['data'].setdefault('rawPbpSupplement',wrapper)
                                continue
                            if (prior_scope=='SAMPLED_PRE_SLATE_GAMES_ONLY' and
                                    new_scope=='SAMPLED_RECENT_TEAM_GAMES_ONLY'):
                                wrapper['data'].setdefault('rawPbpSupplement',prior)
                        if kind=='PLAYER_FINISH_CREDIT' and p.get(fld):
                            previous=p[fld]
                            prior=previous.get('data',{})
                            # Two different evidence windows are not two
                            # conflicting goal claims. Preserve a verified
                            # positive recent PBP/boxscore credit, and let a
                            # positive NHL EDGE season credit establish OWN
                            # goals when the recent eight-game sample was 0.
                            if prior.get('recipient') is True and data.get('recipient') is not True:
                                previous['data'].setdefault('alternateSample',wrapper)
                                continue
                            if (prior.get('recipient') is True and
                                data.get('recipient') is True and
                                prior.get('scope')=='SAMPLED_RECENT_TEAM_GAMES_ONLY' and
                                data.get('scope')=='CURRENT_SEASON_GOALS_FROM_MEASURED_AREAS'):
                                previous['data'].setdefault('seasonGoalSupplement',wrapper)
                                continue
                            if (data.get('recipient') is True and
                                prior.get('recipient') is not True):
                                wrapper['data'].setdefault('recentGameLogSupplement',previous)
                        if kind=='PLAYER_PRESSURE' and p.get(fld):
                            # Favor actual dated appearance shots (list includes
                            # real zero-shot games) over a pooled historical shot
                            # total or MoneyPuck season aggregate.
                            current=p[fld]
                            old_shots=current.get('data',{}).get('recentAppearanceShots')
                            new_shots=data.get('recentAppearanceShots')
                            if isinstance(old_shots,list) and not isinstance(new_shots,list):
                                current['data'].setdefault('shotSampleSupplement',wrapper)
                                continue
                            if (current.get('data',{}).get('evidenceType')==
                                'OFFICIAL_HISTORICAL_SHOT_EVENTS'
                                and data.get('evidenceType')==
                                    'SEASON_AGGREGATE_NOT_RECENT_APPEARANCES'):
                                current['data'].setdefault('seasonAggregate',wrapper)
                                continue
                        p[fld]=wrapper
        refs.append(row['evidence_id'])
    snapshot['attachedEvidenceIds']=refs
    return snapshot

