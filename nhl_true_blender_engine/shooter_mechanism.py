"""Player-owned shot mechanisms from dated events, distinct from rink origin.

No shot type is inferred from a coordinate, goal count, position or reputation.
PBP shot types describe the action; they do not prove rebound/setup dependence,
shot quality or where the puck entered the net.
"""
from __future__ import annotations
from datetime import date
from urllib.parse import urlsplit
from .official_defense_coverage import conservative_zone, detailed_shot_origin_zone

SOURCE_TYPE='OFFICIAL_NHL_DATED_PBP_SHOT_MECHANISM'
MONEYPUCK_SOURCE_TYPE='MONEYPUCK_SHOT_EVENT_CSV'
MULTI_SOURCE_TYPE='MULTI_PROVIDER_DATED_SHOT_MECHANISM'
ORIGIN_TAGS={'OBSERVED_OWN_SHOT_ORIGIN','UNKNOWN','UNVERIFIED',''}

def mechanism_events(events, player_id, slate_date):
    """Retain the actual actor, action, game, clock and attributed source."""
    rows=[]; seen=set()
    cutoff=date.fromisoformat(slate_date)
    for event in events:
        if str(event.get('shooterId'))!=str(player_id):
            continue
        if event.get('type') not in ('goal','shot-on-goal','missed-shot','blocked-shot'):
            continue
        try:
            played=date.fromisoformat(str(event.get('date')))
        except ValueError:
            continue
        if played>=cutoff:
            continue
        shot=event.get('shotType')
        url=event.get('sourceUrl')
        if (not isinstance(shot,str) or not shot.strip() or
                shot.lower() in ('unknown','other') or not isinstance(url,str)):
            continue
        parsed=urlsplit(url)
        gid=str(event.get('gameId') or '')
        provider=event.get('sourceType') or SOURCE_TYPE
        if provider==SOURCE_TYPE:
            source_id=str(event.get('eventId') or '')
            source_valid=bool(
                parsed.scheme=='https' and parsed.netloc=='api-web.nhle.com'
                and parsed.path==f'/v1/gamecenter/{gid}/play-by-play'
                and source_id and source_id!='None')
        elif provider==MONEYPUCK_SOURCE_TYPE:
            source_id=str(event.get('sourceRecordId') or '')
            source_valid=bool(
                parsed.scheme=='https' and parsed.netloc=='peter-tanner.com'
                and parsed.path.startswith('/moneypuck/downloads/shots_')
                and parsed.path.endswith('.zip')
                and source_id and event.get('sourceIdentityIsDatasetRecordNotNhlEventId') is True)
        else:
            source_valid=False
        if not gid or not source_valid:
            continue
        key=(provider,gid,source_id)
        if key in seen:
            continue
        seen.add(key)
        zones=sorted(set(filter(None,(
            conservative_zone(event.get('x'),event.get('y')),
            detailed_shot_origin_zone(event.get('x'),event.get('y'))))))
        rows.append({
            'playerId':str(player_id),'gameId':gid,
            'eventId':source_id if provider==SOURCE_TYPE else None,
            'sourceRecordId':source_id if provider==MONEYPUCK_SOURCE_TYPE else None,
            'sourceIdentityIsDatasetRecordNotNhlEventId':provider==MONEYPUCK_SOURCE_TYPE,
            'sourceType':provider,
            'providerGameId':event.get('providerGameId') if provider==MONEYPUCK_SOURCE_TYPE else None,
            'date':played.isoformat(),'type':event['type'],'shotType':shot,
            'x':event.get('x'),'y':event.get('y'),'originZones':zones,
            'period':event.get('period'),'timeInPeriod':event.get('timeInPeriod'),
            'situationCode':event.get('situationCode'),
            'goalieId':event.get('goalieId'),'sourceUrl':url,
            'scorerPlayerId':(event.get('scorerPlayerId')
                              if provider==SOURCE_TYPE and event['type']=='goal' else None),
            'assist1PlayerId':(event.get('assist1PlayerId')
                              if provider==SOURCE_TYPE and event['type']=='goal' else None),
            'assist2PlayerId':(event.get('assist2PlayerId')
                              if provider==SOURCE_TYPE and event['type']=='goal' else None),
            'historicalGoalCreditedActorIdentity':(
                provider==SOURCE_TYPE and event['type']=='goal'
                and str(event.get('scorerPlayerId') or '')==str(player_id)),
            'historicalCreditedAssistIsNotOwnGoal':True,
        })
    return rows

def shooter_mechanism(player, release, slate_date=None):
    """Review the selected own lane without renaming its origin as archetype."""
    release=release or {}
    wrapper=player.get('shotMechanism') or {}
    data=wrapper.get('data') or {}
    rows=[]
    if (data.get('sourceType') in (SOURCE_TYPE, MONEYPUCK_SOURCE_TYPE, MULTI_SOURCE_TYPE) and
            str(data.get('playerId'))==str(player.get('id')) and
            wrapper.get('observedAt') and wrapper.get('sourceUrl') and
            (slate_date is None or data.get('slateDate')==slate_date)):
        # Revalidate the observations, including the strict pre-slate date and
        # actor/source IDs. A summary count or copied archetype is insufficient.
        events=[{**e,'shooterId':e.get('playerId')} for e in data.get('events',[])
                if isinstance(e,dict)]
        try:
            checked=mechanism_events(events,player.get('id'),data['slateDate'])
        except (KeyError,ValueError):
            checked=[]
        # G4 is the shooter's own mechanism review: release/action/quality
        # evidence belongs to the player regardless of which opposing-goalie
        # lane G0/G5 later selects. Exact shooter-to-goalie lane alignment is
        # G5's responsibility; filtering G4 by release.zone duplicated G5 and
        # made a valid player mechanism appear NOT_EXECUTED whenever their
        # historical shot-origin sample did not include tonight's selected lane.
        rows=checked
    types=sorted({e['shotType'] for e in rows})
    raw=player.get('release') or {}
    archetype=(raw.get('data') or {}).get('archetype')
    # Existing independently sourced scouting may explicitly describe a
    # finishing action. The known location-only adapter is never that proof.
    explicit=(isinstance(archetype,str) and archetype.upper() not in ORIGIN_TAGS
              and any(word in archetype.lower() for word in
                  ('wrist','snap','slap','tip','deflect','backhand','wrap',
                   'rebound','poke','batting')))
    explicit=bool(explicit and raw.get('sourceUrl') and raw.get('observedAt'))
    supported=bool(types or explicit)
    # Independently credited goals are stronger finishing evidence than
    # shot-type counts. Preserve shot actions and GOAL actions separately;
    # never infer shot quality, puck-entry location or setup independence.
    # Only NHL official PBP identifies a credited goal in this independent
    # mechanism review. A MoneyPuck GOAL is useful corroborating shot-action
    # evidence, never an additional official goal for the same scorer.
    # Keep both provider records; do not combine them as two goal credits.
    goal_events=[e for e in rows if e['type']=='goal'
                 and e['sourceType']==SOURCE_TYPE]
    additional_provider_goals=[e for e in rows if e['type']=='goal'
                               and e['sourceType']==MONEYPUCK_SOURCE_TYPE]
    own_goal_types=sorted({e['shotType'] for e in goal_events})
    selected_zone=release.get('zone')
    selected_lane_goals=[e for e in goal_events
                         if selected_zone and selected_zone in e['originZones']]
    return {
        'ownCreditedShotTypeGoals':goal_events,
        'historicalGoalActorChain':[
            {'gameId':e['gameId'],'eventId':e['eventId'],'date':e['date'],
             'scorerPlayerId':e.get('scorerPlayerId'),
             'assist1PlayerId':e.get('assist1PlayerId'),
             'assist2PlayerId':e.get('assist2PlayerId'),
             'opponentGoalieId':e.get('goalieId'),
             'shotType':e.get('shotType'),'originZones':e.get('originZones'),
             'situationCode':e.get('situationCode'),'sourceUrl':e['sourceUrl'],
             'notEvidenceOfFutureGoalCredit':True}
            for e in goal_events
            if e.get('historicalGoalCreditedActorIdentity') is True],
        'ownCreditedGoalShotTypes':own_goal_types,
        'additionalProviderGoalEventObservations':additional_provider_goals,
        'MoneyPuckShotActionsCannotDoubleCountOfficialGoals':True,
        'selectedGoalieWeakLaneOwnGoalEvents':selected_lane_goals,
        'selectedGoalieWeakLaneOwnGoalEventCount':len(selected_lane_goals),
        'mechanismGoalLinkIsEventLevel':True,
        'shotActionAloneNeverProvesGoal':True,
        'supported':supported,
        'archetype':('observed '+', '.join(types)+' release') if types else
                    archetype if explicit else None,
        'observedShotTypes':types,'releaseOriginReference':release.get('zone'),
        'ownMechanismEvents':rows,
        'sourceIds':sorted({e['sourceUrl'] for e in rows} |
                           ({raw['sourceUrl']} if explicit else set())),
        'sourceObservedAt':wrapper.get('observedAt') if rows else raw.get('observedAt'),
        'originOnlyIsNotArchetype':not supported,
        'setupDependenceNotInferred':True,
        'reboundOrShotQualityNotInferred':True,
        'goalMouthPlacementNotInferred':True,
    }
