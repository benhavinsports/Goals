"""Original G4/G5/G10.5 scorer-to-goalie route provenance, research only.

Every historical finishing route survives; no historical goal total or shots
rank a future scorer. Same rink origin is NOT goal-mouth shot placement.
"""
from .shooter_mechanism import shooter_mechanism, SOURCE_TYPE

def _zone(value):
    return str(value or '').strip().casefold().replace('_',' ').replace('-',' ')

def verified_direct_routes(player, goalie_weak_zones, goalie_peer_context,
                           defensive_coverage=None, slate_date=None):
    release=(player.get('release') or {}).get('data') or {}
    weak=goalie_weak_zones or {}
    peer=(goalie_peer_context or {}).get('data') or {}
    observed=peer.get('observedAreas') or {}
    coverage=(defensive_coverage or {}).get('data') or {}
    concessions=coverage.get('zoneConcessions') or {}
    own_events=shooter_mechanism(player,release,slate_date).get('ownCreditedShotTypeGoals') or []
    routes=[]
    for route in release.get('allRoutes') or []:
        if not isinstance(route,dict):continue
        zone=route.get('zone')
        if not isinstance(zone,str) or _zone(zone) not in {_zone(z) for z in weak}:
            continue
        own=[ev for ev in own_events if ev.get('type')=='goal'
             and ev.get('sourceType')==SOURCE_TYPE
             and _zone(zone) in {_zone(z) for z in ev.get('originZones') or []}]
        goalie_goals=[
            e for label,value in observed.items()
            if _zone(label)==_zone(zone) and isinstance(value,dict)
            for e in value.get('officialConcededGoalEvents') or []
            if e.get('shotType') and e.get('sourceUrl')]
        # Preserve every credited source goal, but do not manufacture a
        # Cartesian product of supposedly independent identical goal events.
        types=sorted({str(e.get('shotType') or '').strip().casefold()
                      for e in own if e.get('shotType')} &
                     {str(e.get('shotType') or '').strip().casefold()
                      for e in goalie_goals if e.get('shotType')})
        matches=[]
        for typ in types:
            shot=next(e for e in own if str(e['shotType']).strip().casefold()==typ)
            allowed=next(e for e in goalie_goals if str(e['shotType']).strip().casefold()==typ)
            matches.append({
                'scorerId':str(player.get('id')),
                'scorerGoalGameId':shot.get('gameId'),
                'scorerGoalEventId':shot.get('eventId'),
                'scorerGoalShotType':shot['shotType'],
                'scorerGoalSourceUrl':shot.get('sourceUrl'),
                'goalieConcededGoalGameId':allowed.get('gameId'),
                'goalieConcededGoalEventId':allowed.get('eventId'),
                'goalieConcededGoalSourceUrl':allowed.get('sourceUrl'),
                'historicalEventsMayBeDifferentGames':True,
                'notFutureGoalCertainty':True,
            })
        defense=next((value for name,value in concessions.items()
                      if _zone(name)==_zone(zone)),None)
        routes.append({
            'zone':zone,
            'releaseSourceUrl':route.get('sourceUrl') or (player.get('release') or {}).get('sourceUrl'),
            'historicalOwnCreditedGoalsInSourceZone':len(own),
            'observedOwnGoalEvents':[
                {k:e.get(k) for k in ('gameId','eventId','date','shotType',
                   'sourceUrl','situationCode','assist1PlayerId','assist2PlayerId')}
                for e in own],
            'goalieConcededGoalEvidenceCount':len(goalie_goals),
            'actualGoalActionMatches':matches,
            'goalActionMatched':bool(matches),
            'defenseSeparatelyReviewed':bool(isinstance(defense,dict)
                and defense.get('independentGoalConcessionReview') is True),
            'historicalTotalsDoNotRankRoutes':True,
            'rinkOriginNotGoalMouthPlacement':True,
        })
    matched=[r for r in routes if r['goalActionMatched']]
    return {
        'playerId':str(player.get('id')),
        'G0GoalieWeakOwnGoalRoutes':routes,
        'sourceVerifiedPhysicalGoalActionRoutes':matched,
        'physicalGoalActionRouteCount':len(matched),
        'singleRouteOnlyWhenExactlyOneSourceMatched':
            matched[0]['zone'] if len(matched)==1 else None,
        'multipleRoutesNotResolvedByHistoricalCounts':len(matched)>1,
        'noPhysicalActionMatchNotProofScorerCannotScore':not bool(matched),
        'historicalEventsCannotCertifyTonightScorer':True,
    }
