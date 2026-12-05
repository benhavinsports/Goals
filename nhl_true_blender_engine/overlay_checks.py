"""Independent Phase-1 Step0..Step14 overlay.

Based on the recovered Phase-1 operational mapping (2026-11-14), not a copy
of master-gate verdicts. Each check observes the sourced inputs independently
BEFORE G18; missing facts are recorded, never asserted as PASS. Step 13 is
qualitative and nonblocking. Step 8 never invents shift-by-shift metrics.
"""
from __future__ import annotations

from .semantic_certification import audit_gate
from .rival_scope import g17_resolved_without_eliminated_rivals
from .route_continuation import observed_own_shot_appearances, observed_dated_recurrence
from .shooter_mechanism import shooter_mechanism
from .recent_origin import independently_dated_origin_route, independently_bounded_origin_route

STEP_ORDER=([f'Step{i}' for i in range(11)]+['Step10.5']+
            [f'Step{i}' for i in range(11,15)])


def _zone_key(value):
    return str(value or '').casefold().replace('_',' ').strip()


def credited_goal_zone_match(scorer_goal_events, goalie_goal_events, zone):
    """Compare actual credited scorer and goalie goals by rink-origin zone only.

    Shot type belongs to Step10/G5 mechanism comparison. Recent recurrence
    belongs to Step9/G7. Neither is a prerequisite for this independent zone
    comparison.
    """
    key = _zone_key(zone)
    if not key:
        return {
            'scorerCreditedGoalEventsInZone': [],
            'goalieCreditedConcessionEventsInZone': [],
            'scorerCreditedGoalZones': [],
            'goalieCreditedGoalZones': [],
            'goalieWeakOriginMatch': False,
            'creditedGoalZoneMatch': False,
        }
    scorer = [
        event for event in (scorer_goal_events or [])
        if isinstance(event, dict) and event.get('type') == 'goal'
        and event.get('historicalGoalCreditedActorIdentity') is True
        and key in {_zone_key(origin) for origin in event.get('originZones') or []}
    ]
    goalie = [
        event for event in (goalie_goal_events or [])
        if isinstance(event, dict) and event.get('actualCreditedGoalConceded') is True
        and _zone_key(event.get('shotOrigin')) == key
    ]
    scorer_zones = sorted({
        str(origin) for event in scorer
        for origin in event.get('originZones') or []
        if _zone_key(origin) == key
    })
    goalie_zones = sorted({
        str(event.get('shotOrigin')) for event in goalie
        if isinstance(event.get('shotOrigin'), str)
    })
    matched = bool(scorer and goalie)
    return {
        'scorerCreditedGoalEventsInZone': scorer,
        'goalieCreditedConcessionEventsInZone': goalie,
        'scorerCreditedGoalZones': scorer_zones,
        'goalieCreditedGoalZones': goalie_zones,
        'goalieWeakOriginMatch': matched,
        'creditedGoalZoneMatch': matched,
    }

def independent_overlay(game,attacker,player,teammates,goalie,release,
                        recurrence,challenger_rows,stage,receipt,evidence_data,gate_record,only_steps=None,
                        eliminated_rivals=()):
    records=[]
    g=goalie.get('data') or {}
    weak=g.get('weakZones') or {}
    zone=(release or {}).get('zone')
    dep=player.get('deployment')
    deploy=evidence_data(dep) or {}
    context=game.get('context')
    ctx=evidence_data(context) or {}
    roster=game.get('rosters',{}).get(attacker)
    roster_data=evidence_data(roster) or {}
    coverage=game.get('coverage',{}).get(attacker)
    cov=evidence_data(coverage) or {}
    red=cov.get('redStrongZones') or []  # retained as non-selection diagnostic context
    raw_release=player.get('release')
    pressure=player.get('pressure')
    pres=evidence_data(pressure) or {}
    observed_shots=observed_own_shot_appearances(pres)
    dated_recurrence=observed_dated_recurrence(recurrence,observed_shots)
    own=player.get('finishOwnership')
    own_data=evidence_data(own) or {}
    c=player.get('contradictions')
    contra=evidence_data(c) or {}
    who=player.get('whoAnomaly')
    who_data=evidence_data(who) or {}
    jersey=player.get('jersey')
    date=game.get('date')
    birth=player.get('birthDate') or player.get('birthdate')
    milestone=player.get('milestone')
    def src(*rows):
        return sorted(set(row['sourceUrl'] for row in rows if receipt(row)))
    def emit(step,ok,evidence,sources=(),contradiction=False,neutral=False):
        if only_steps is not None and step not in only_steps:
            return
        if not isinstance(evidence,dict):
            raise ValueError('Overlay evidence must be a recorded dictionary')
        verdict=('PASS' if ok else 'ELIMINATED' if contradiction else 'NOT_EXECUTED')
        detail={**evidence,'independentOverlayEvaluation':True,
                'checkedBeforeG18':True,'masterGateVerdictCopied':False,
                'nonblocking':bool(neutral)}
        if verdict=='PASS':
            gaps=audit_gate(step,detail,list(sources),stage)
            if gaps:
                verdict='NOT_EXECUTED'
                detail['semanticProofGaps']=gaps
                detail['evidenceReviewedButInsufficient']=True
        records.append(gate_record(game,player['id'],step,verdict,detail,list(sources)))
    # Step0 independently checks the exact target goalie's actual credited
    # goal concessions. Shot-derived weak areas cannot establish this review.
    goalie_peer=game.get('goaliePeerContexts',{}).get(str(g.get('goalieId')))
    goalie_peer_data=evidence_data(goalie_peer) or {}
    goalie_goal_events=[
        event for area in (goalie_peer_data.get('observedAreas') or {}).values()
        if isinstance(area,dict)
        for event in (area.get('officialConcededGoalEvents') or [])
        if isinstance(event,dict) and
           event.get('actualCreditedGoalConceded') is True and
           str(event.get('goalieId') or '')==str(g.get('goalieId'))
    ]
    goalie_goal_zones=sorted({
        str(event.get('shotOrigin')) for event in goalie_goal_events
        if isinstance(event.get('shotOrigin'),str) and event.get('shotOrigin')
    })
    step0_goal_reviewed=bool(
        receipt(goalie_peer) and goalie_goal_events and goalie_goal_zones and
        goalie_peer_data.get('samplePeerPopulationStable') is True and
        goalie_peer_data.get('peerPopulationIndependentOfProjectedStarters') is True)
    # Each step is an independent source check; do not reuse G0-G18 verdicts.
    emit('Step0',step0_goal_reviewed,
         {'attackSide':attacker,'targetGoalie':g.get('goalieId'),
          'status':g.get('status'),
          'goalieCreditedGoalEvents':goalie_goal_events,
          'goalieCreditedGoalZones':goalie_goal_zones,
          'goalieGoalOnlyHistoryReviewed':step0_goal_reviewed,
          'shotMetricsNotUsedForStep0':True,
          'projectedVsConfirmedSeparated':True},
         src(goalie,goalie_peer))
    source_players=roster_data.get('players')
    eligible=bool(isinstance(source_players,list) and
                  any(str(x.get('id'))==str(player.get('id')) for x in source_players))
    emit('Step1',bool(receipt(roster) and eligible),
         {'sourcePlayerCount':len(source_players) if isinstance(source_players,list) else None,
          'candidateOnCurrentRoster':eligible,
          'availability':player.get('availability','UNVERIFIED'),
          'dressedNotInferredFromRoster':True},src(roster))
    has_venue=bool(ctx.get('venueHome') or ctx.get('venue'))
    has_rest=bool(ctx.get('homeRestDays') is not None and
                  ctx.get('awayRestDays') is not None or ctx.get('rest'))
    emit('Step2',bool(receipt(context) and has_venue and has_rest),
         {'venue':ctx.get('venueHome') or ctx.get('venue'),
          'homeRestDays':ctx.get('homeRestDays'),
          'awayRestDays':ctx.get('awayRestDays'),
          'travelMiles':ctx.get('travelMiles'),
          'actualVenue':ctx.get('venue'),
          'startUTC':ctx.get('startUTC'),
          'teamScheduleSequences':ctx.get('teamScheduleSequences'),
          'scheduledVenueTransitions':ctx.get('scheduledVenueTransitions'),
          'homeBackToBack':ctx.get('homeBackToBack'),
          'awayBackToBack':ctx.get('awayBackToBack'),
          'scheduleSequenceIsNotObservedFlightOrFatigue':True,
          'travelDistanceNotInvented':ctx.get('travelMiles') is None,
          'restSourceReviewed':has_rest,
          'contextSourcePresent':receipt(context)},src(context))
    # Step3 is the credited-goal ZONE comparison only. Do not require a
    # recent goal date (Step9) or a matching shot type (Step10).
    mechanism=shooter_mechanism(player,release,game.get('date'))
    goalie_peer=game.get('goaliePeerContexts',{}).get(str(g.get('goalieId')))
    goalie_peer_data=evidence_data(goalie_peer) or {}
    goalie_goal_events=[]
    for area,detail in (goalie_peer_data.get('observedAreas') or {}).items():
        if _zone_key(area)==_zone_key(zone):
            goalie_goal_events.extend([
                event for event in (detail.get('officialConcededGoalEvents') or [])
                if isinstance(event,dict) and
                   event.get('actualCreditedGoalConceded') is True and
                   str(event.get('goalieId') or '')==str(g.get('goalieId'))
            ])
    zone_match=credited_goal_zone_match(
        (mechanism or {}).get('ownCreditedShotTypeGoals') or [],
        goalie_goal_events, zone)
    opponent_defender_avoid_zone=(
        _zone_key(zone) in {_zone_key(x) for x in red}
        if isinstance(cov.get('redStrongZones'),list) else None
    )
    step3_goal_match=bool(zone_match['creditedGoalZoneMatch'])
    emit('Step3',step3_goal_match,
         {'targetGoalieId':g.get('goalieId'),
          **zone_match,
          'opponentDefenderAvoidZone':opponent_defender_avoid_zone,
          'shotTypeNotUsedAsStep3Veto':True,
          'recentGoalRecurrenceNotRequiredAtStep3':True,
          'recentGoalRecurrenceBelongsToStep9':True,
          'shotTypeMechanismMatchBelongsToStep10':True,
          'shotOriginOverlapIsDiagnosticOnly':True,
          'shotMetricsCannotPassOrEliminateStep3':True,
          'goalOriginIsApproximateRinkOriginNotGoalMouth':True},
         sorted(set(src(player.get('shotMechanism'),goalie_peer,coverage)
                    +list((mechanism or {}).get('sourceIds') or []))),
         contradiction=False)
    # Step4 separately reviews the SAME dated pregame observations but
    # does not copy master G7's disposition or mark a single attempt recurring.
    emit('Step4',dated_recurrence['datedGoalRecurrence'],
         {'datedActualAppearances':recurrence.get('appearanceDates') if recurrence else None,
          'datedCreditedGoalDates':recurrence.get('distinctGoalDates') if recurrence else None,
          'noMissedGameZeroFilled':True,'oneActualGoalDateIsSufficient':True,
          **dated_recurrence},
         src(player.get('gameLog'),player.get('mappedGoals'),
             player.get('officialGoalTotal'),pressure),
         contradiction=bool(recurrence and not dated_recurrence['datedGoalRecurrence']))
    own_mechanism=bool(receipt(raw_release) and release and mechanism['supported']
                      and isinstance(release.get('ownedGoals'),int)
                      and release['ownedGoals']>=0)
    emit('Step5',own_mechanism,
         {'ownedArchetype':mechanism.get('archetype'),
          'individualMechanismReview':mechanism,
          'sourcedOwnShotsOnNet':release.get('attempts') if release else None,
          'creditedGoalsByOrigin':release.get('ownedGoals') if release else None,
          'exactShotVelocityNotAvailable':True,
          'attemptsAreNotAllShotAttempts':True},
         sorted(set(src(raw_release)+mechanism['sourceIds'])))
    valid_role=bool(receipt(dep) and deploy.get('EV') and
                    deploy.get('status') in ('PROJECTED','CONFIRMED'))
    emit('Step6',valid_role,
         {'EV':deploy.get('EV'),'PP':deploy.get('PP'),'PK':deploy.get('PK'),
          'sourceStatus':deploy.get('status'),
          'confirmationSeparatelyLabeled':True,
          'unverifiedSpecialTeamsNotPromoted':deploy.get('PP') is None or deploy.get('PK') is None},
         src(dep))
    # Mandatory archetype tagging occurs before G18's path decision.
    tag={'playerId':str(player.get('id')),'archetype':mechanism.get('archetype'),
         'individualMechanismReview':mechanism,
         'directOwnShotOrigin':zone,'goalieVulnerableAreas':sorted(weak),
         'sourceTaggedBeforeFinalPick':True}
    # Step7 tags the shooter's OWN observed mechanism independently of the
    # opposing-goalie zone comparison, which belongs to G5 / Step3. Do not
    # duplicate G5 as a hidden G4 archetype veto.
    emit('Step7',bool(own_mechanism),tag,
         sorted(set(src(raw_release,goalie)+mechanism['sourceIds'])))
    shifts=cov.get('shiftByShift') or cov.get('defensiveShiftEvents')
    # Step 8's original scope is independent TEAM defensive shift coverage.
    # G5 and G9, not Step 8, adjudicate exact scorer-to-goalie zone matches.
    # Never demote a genuine sourced team shift review just because a roster
    # member has zero observed OWN NHL EDGE shot-origin samples or because
    # its EDGE zone is not an exact PBP coordinate polygon. Crucially, do
    # not claim the individual player's scoring zone has an on-ice match.
    # These are official historical on-ice defensive groups joined to an
    # actual contemporaneous PBP shot, NOT projected tonight lines.
    actual_shifts=[e for e in shifts
          if isinstance(e,dict)
          and isinstance(e.get('defendingOnIcePlayerIds'),list)
          and 3<=len(e['defendingOnIcePlayerIds'])<=7
          and isinstance(e.get('officialShiftChartUrl'),str)
          and e['officialShiftChartUrl'].startswith('https://api.nhle.com/')
          and isinstance(e.get('officialPlayByPlayUrl'),str)
          and e['officialPlayByPlayUrl'].startswith('https://api-web.nhle.com/')
          and e.get('zone') and e.get('gameId')
          and e.get('period') is not None and e.get('eventClock')
          ] if isinstance(shifts,list) else []
    area_shifts=[e for e in actual_shifts if zone and e.get('zone')==zone]
    shift_urls=[url for url in (cov.get('shiftSourceUrls') or [])
                if isinstance(url,str)
                and url.startswith('https://api.nhle.com/stats/rest/en/shiftcharts')]
    sourced_team_shift_review=bool(
        receipt(coverage) and actual_shifts and shift_urls and
        isinstance(cov.get('actualDefensiveShiftMatches'),int) and
        cov['actualDefensiveShiftMatches']>=len(actual_shifts))
    emit('Step8',sourced_team_shift_review,
         {'originalPhase1Scope':'INDEPENDENT_TEAM_DEFENSIVE_COVERAGE_SHIFT_EVIDENCE',
          'sourceDefensiveGreenZones':cov.get('greenWeakZones'),
          'sourceDefensiveRedZones':red,
          'actualShiftByShiftObserved':bool(actual_shifts),
          'observedHistoricalShiftEvents':cov.get('actualDefensiveShiftMatches'),
          'actualMatchingAreaShiftEvents':len(area_shifts),
          'matchingArea':zone,
          'specificPlayerZoneShiftEvidenceProven':bool(area_shifts),
          'specificPlayerZoneNotAssumedFromTeamShifts':True,
          'playerOwnScoringAreaNotVerified':not bool(zone),
          'observedOnIceSamples':(area_shifts or actual_shifts)[:5],
          'officialShiftChartSourceCount':len(shift_urls),
          'historicalShiftsNotTonightLineupConfirmation':True,
          'independentShotOriginConcessionsAvailable':bool(cov.get('zoneConcessions')),
          'cannotInferSpecificLaneFromTeamShiftSample':not bool(area_shifts),
          'cannotInferShiftMatchupsFromShotOrigins':not bool(area_shifts)},
         sorted(set(src(coverage)+shift_urls)),
         # The original rule keeps missing shift-by-shift evidence as
         # uncertainty. It is a modifier, never a veto over a separately
         # evidenced shooter-to-goalie route.
         neutral=not sourced_team_shift_review)
    # Step9 independently reviews recent credited goals in the selected
    # scorer-origin lane. Attempts and on-net shot pressure are not selection
    # evidence and cannot pass or eliminate this original overlay function.
    recent_goal_route=independently_dated_origin_route(player,zone)
    recent_origin_data=evidence_data(player.get('recentOrigin')) or {}
    goal_route_reviewed=bool(
        recent_goal_route and
        recent_origin_data.get('sampleAsOfSlateDate')==game.get('date'))
    goal_route_events=(recent_goal_route or {}).get('goalDates') or []
    goal_route_active=bool(goal_route_reviewed and goal_route_events)
    emit('Step9',goal_route_active,
         {'goalContinuationInSelectedRoute':goal_route_active,
          'datedGoalEventsInSelectedRoute':goal_route_events,
          'goalGameIdsInSelectedRoute':(recent_goal_route or {}).get('goalGameIds') or [],
          'selectedRouteRecentCreditedGoals':(recent_goal_route or {}).get('ownedGoals'),
          'selectedRouteRecentOrigin':recent_goal_route,
          'shotsAreContextOnlyNotSelectionEvidence':True,
          'shotPressureCannotPassOrEliminateStep9':True},
         src(player.get('mappedGoals'),player.get('recentOrigin')),
         contradiction=False)
    own_goal_events=(mechanism or {}).get('ownCreditedShotTypeGoals') or []
    step10_goal_matches=[
        {'scorerGoalGameId':own.get('gameId'),
         'scorerGoalEventId':own.get('eventId'),
         'goalieConcededGoalGameId':allowed.get('gameId'),
         'goalieConcededGoalEventId':allowed.get('eventId'),
         'shotType':own.get('shotType'),'goalOrigin':allowed.get('shotOrigin')}
        for own in own_goal_events
        for allowed in goalie_goal_events
        if str(own.get('shotType') or '').casefold()==
           str(allowed.get('shotType') or '').casefold() and
           str(allowed.get('shotOrigin') or '').casefold().replace('_',' ').strip()==
           str(zone or '').casefold().replace('_',' ').strip()
    ]
    step10_goal_match=bool(step10_goal_matches)
    emit('Step10',step10_goal_match,
         {'targetGoalieId':g.get('goalieId'),'ownCreditedGoalOrigin':zone,
          'ownRouteArea':zone,
          'scorerCreditedGoalEvents':own_goal_events,
          'goalieCreditedConcessionEvents':goalie_goal_events,
          'creditedGoalToCreditedGoalMatches':step10_goal_matches,
          'shotMetricsCannotPassOrEliminateStep10':True,
          'goalOriginIsApproximateRinkOriginNotGoalMouth':True},
         src(player.get('mappedGoals'),player.get('recentOrigin'),goalie_peer))
    rivals=[x for x in teammates if str(x.get('id'))!=str(player.get('id')) and
            x.get('availability') not in ('OUT','SCRATCHED','INJURED')]
    reviewed={str(x.get('challengerId')):x for x in challenger_rows}
    all_reviewed=len(reviewed)==len(rivals) and all(str(x.get('id')) in reviewed for x in rivals)
    matching=[x for x in challenger_rows if x.get('sameLane')]
    good_verdicts={'DEFEATED','DIFFERENT_TARGET_LANE','SOURCE_VERIFIED_ZERO_CREDITED_GOALS_IN_DIRECT_LANE'}
    no_conflicts=all(x.get('status') in good_verdicts for x in challenger_rows)
    rival_src=sorted(set(url for x in challenger_rows for url in x.get('sourceUrls',[])
                        if isinstance(url,str) and url.startswith('https://')))
    emit('Step10.5',bool(all_reviewed and no_conflicts),
         {'adjacentShadowCount':len(matching),'everyActiveRivalReviewed':all_reviewed,
          'sourceVerifiedOutcomes':[{'rivalId':x.get('challengerId'),
             'status':x.get('status'),'sameLane':x.get('sameLane',False)}
               for x in challenger_rows],
          'noUnjustifiedTransfer':not no_conflicts,
          'sourceBackedRivalCount':len(rival_src)},rival_src)
    who_proved=bool(receipt(who) and who_data.get('directIndependentRoute') is True
                   and isinstance(who_data.get('mechanism'),str)
                   and who_data['mechanism'].strip())
    emit('Step11',bool(receipt(raw_release) and (who_proved or not receipt(who))),
         {'blueLineOrUnusualPath':who_data.get('mechanism') if who_proved else None,
          'WHOPathActuallySourceSupported':who_proved,'noWHOQuota':True,
          'neutralAbsenceOfWHOIsNotAnomaly':not who_proved},src(who,raw_release),neutral=True)
    emit('Step12',bool(all_reviewed and no_conflicts),
         {'challengerCount':len(rivals),'comparisonRows':len(challenger_rows),
          'depthAndDefenseIncluded':True,'unresolvedChallengers':[
             x.get('challengerId') for x in challenger_rows if
             x.get('status') not in good_verdicts]},
         sorted(set(rival_src+src(roster))))
    # Qualitative name / date / jersey / birth / milestone *review*, no formula
    # or arbitrary numerology weights. Unknowns remain explicitly unknown.
    date_digits=''.join(x for x in str(date or '') if x.isdigit())
    jersey_digits=''.join(x for x in str(jersey or '') if x.isdigit())
    qualitative={'name':player.get('name'),'slateDate':date,'jersey':jersey,
        'birthDate':birth,'dateDigits':date_digits,
        'jerseyDigits':jersey_digits,
        'sharedJerseyDateDigits':sorted(set(jersey_digits)&set(date_digits)),
        'verifiedMilestone':evidence_data(milestone) if receipt(milestone) else None,
        'birthDateVerified':bool(birth),'milestoneVerified':receipt(milestone),
        'gematriaNumericFormulaRequired':False,
        'noNumerologyWeightOrRanking':True,'qualitativeReviewActuallyPerformed':True}
    emit('Step13',bool(date and player.get('name')),qualitative,
         src(milestone,roster),neutral=True)
    sources=src(c,goalie,dep,raw_release)
    contradiction_clear=bool(receipt(c) and
        contra.get('goalieStrengthReview') is not None and
        contra.get('lineupDisagreementReview') is not None and
        contra.get('strongestRivalReview') is not None and
        contra.get('unresolved') is not True)
    # Same meaningful-rival scope as G10.5/G16/G17: an ELIMINATED teammate
    # cannot keep the contradiction review open; nothing else is relaxed.
    step14_live=g17_resolved_without_eliminated_rivals(contra,eliminated_rivals)
    if not contradiction_clear and receipt(c) and step14_live['resolved']:
        contradiction_clear=True
    emit('Step14',contradiction_clear,
         {'reviewedGoalieStrength':contra.get('goalieStrengthReview'),
          'reviewedLineupDisagreement':contra.get('lineupDisagreementReview'),
          'reviewedRivals':bool(contra.get('strongestRivalReview')),
          'sourceContradictionsUnresolved':contra.get('unresolved') is True and not step14_live['resolved'],
          'eliminatedRivalsIgnoredInRivalReview':step14_live['ignoredEliminatedRivals'] or None,
          'preservesUnresolvedEvidence':True},
         sources)
    actual=[r['gate'] for r in records]
    expected=STEP_ORDER if only_steps is None else [step for step in STEP_ORDER if step in only_steps]
    if actual!=expected:
        raise ValueError('Requested gate-time source observations missing or reordered')
    return records

