"""Official NHL historical event evidence. Coordinates describe rink lanes, NOT
anatomical glove/blocker/five-hole weakness. Source identity and dates retained.
"""
from __future__ import annotations
import asyncio
import hashlib
import json
from datetime import date, datetime, timezone
from .enrichment import ingest
from .official_boxscore_history import collect_sampled_boxes
from .official_defense_coverage import make_coverage,conservative_zone,detailed_shot_origin_zone
from .shift_coverage import collect_shift_coverage
from .secondary_sources import TEAM_SLUGS
from .shooter_mechanism import mechanism_events, MULTI_SOURCE_TYPE as MECHANISM_SOURCE
from .moneypuck_shot_events import collect_moneypuck_shot_mechanisms, SOURCE_TYPE as MECHANISM_SOURCE_MP
from .shooter_mechanism import SOURCE_TYPE as MECHANISM_SOURCE_NHL

def _versioned_receipt_id(base,payload):
    """Append immutable source-data revisions; identical reruns stay idempotent."""
    digest=hashlib.sha256(json.dumps(
        payload,sort_keys=True,separators=(",",":"),default=str).encode("utf-8")
        ).hexdigest()[:20]
    return f"{base}-{digest}"


SHOT_TYPES = {"goal", "shot-on-goal", "missed-shot", "blocked-shot"}
ON_NET = {"goal", "shot-on-goal"}

def extract_events(raw, game_id, played_date):
    plays = raw["data"].get("plays", [])
    if not isinstance(plays, list):
        raise ValueError("Historical play-by-play missing plays")
    shots = []
    for event_index, event in enumerate(plays):
        typ = event.get("typeDescKey")
        if typ not in SHOT_TYPES:
            continue
        if (event.get("periodDescriptor") or {}).get("periodType") == "SO":
            continue
        details = event.get("details") or {}
        # Never substitute a passer/shot-participant for the NHL's
        # explicitly credited goal scorer. Shot events use shooter identity;
        # scored goals use their own scoringPlayerId field.
        shooter = (details.get("scoringPlayerId") if typ == "goal"
                   else details.get("shootingPlayerId"))
        if not shooter:
            continue
        shots.append({
            "gameId": str(game_id), "date": played_date,
            # Preserve source identity when a PBP revision omits both official
            # eventId and sortOrder. The index is scoped to this immutable
            # source game receipt and is not misrepresented as an NHL event ID.
            "eventId": str(event.get("eventId") if event.get("eventId") is not None
                           else event.get("sortOrder") if event.get("sortOrder") is not None
                           else f"play-index-{event_index}"),
            "sourceType": "OFFICIAL_NHL_DATED_PBP_SHOT_MECHANISM",
            "shooterId": str(shooter),
            "scorerPlayerId": str(shooter) if typ == "goal" else None,
            "assist1PlayerId": (str(details["assist1PlayerId"])
                                if typ == "goal" and details.get("assist1PlayerId") else None),
            "assist2PlayerId": (str(details["assist2PlayerId"])
                                if typ == "goal" and details.get("assist2PlayerId") else None),
            "goalEventActorIdentityIsSourceCredited": typ == "goal",
            "goalieId": str(details["goalieInNetId"]) if details.get("goalieInNetId") else None,
            "type": typ,
            # Preserve the actual shot-action label across NHL payload revisions.
            "shotType": (details.get("shotType")
                         or details.get("shotTypeDescKey")
                         or details.get("shotTypeDescription")),
            "period":(event.get("periodDescriptor") or {}).get("number"),
            "timeInPeriod":event.get("timeInPeriod"),
            "situationCode":event.get("situationCode"),
            "x": details.get("xCoord"), "y": details.get("yCoord"),
            "zone": details.get("zoneCode"),
            "ownerTeamId": str(details["eventOwnerTeamId"])
                            if details.get("eventOwnerTeamId") is not None else None,
            "sourceUrl": raw["url"]
        })
    return shots

def shooter_summary(events, player_id):
    own = [e for e in events if e["shooterId"] == str(player_id)]
    on_net = [e for e in own if e["type"] in ON_NET]
    goals = [e for e in own if e["type"] == "goal"]
    by_type = {}
    for e in own:
        k = e["shotType"] or "unknown"
        by_type.setdefault(k, {"attempts": 0, "goals": 0})
        by_type[k]["attempts"] += 1
        by_type[k]["goals"] += e["type"] == "goal"
    return {"attempts": len(own), "shotsOnGoal": len(on_net),
            "ownedGoals": len(goals), "byShotType": by_type,
            "appearanceDatesWithAttempts": sorted({e["date"] for e in own}),
            "goalEvents": goals}

def goalie_summary(events, goalie_id):
    own = [e for e in events if e["goalieId"] == str(goalie_id) and e["type"] in ON_NET]
    by_type = {}
    for e in own:
        k = e["shotType"] or "unknown"
        by_type.setdefault(k, {"shots": 0, "goalsAgainst": 0})
        by_type[k]["shots"] += 1
        by_type[k]["goalsAgainst"] += e["type"] == "goal"
    return {"shotsWithGoalieIdentity": len(own),
            "goalsAgainst": sum(e["type"] == "goal" for e in own),
            "byShotType": by_type,
            "anatomicalWeaknessVerified": False,
            "note": "Shot type and rink coordinates cannot establish glove/blocker/five-hole."}

def measured_recent_shooter_origins(events,player_id):
    """Positive, independently attributed, pre-slate shooter PBP origin proof.

    NHL play-by-play rink x/y is an APPROXIMATE shooting origin, never an
    anatomical goalie target nor an exact NHL EDGE tracking polygon.
    Only own goals/on-net shots count; assists and blocked/missed shots do not.
    Each zone retains per-game counts so the engine can normalize by actual
    boxscore appearances instead of comparing cumulative season totals.
    """
    zones={}
    seen=set()
    for event in events:
        if (str(event.get("shooterId"))!=str(player_id)
            or event.get("type") not in ON_NET):
            continue
        key=(str(event.get("gameId")),str(event.get("eventId")))
        if key in seen:
            continue
        seen.add(key)
        game_id=str(event.get("gameId"))
        day=str(event.get("date") or "")
        labels=set(filter(None,(conservative_zone(event.get("x"),event.get("y")),
                                detailed_shot_origin_zone(event.get("x"),event.get("y")))))
        for name in labels:
            row=zones.setdefault(name,{"shotsOnGoal":0,"ownedGoals":0,
                                        "gameIds":set(),"sourceUrls":set(),
                                        "byGame":{}})
            row["shotsOnGoal"]+=1
            goal=int(event["type"]=="goal")
            row["ownedGoals"]+=goal
            row["gameIds"].add(game_id)
            if event.get("sourceUrl"):
                row["sourceUrls"].add(event["sourceUrl"])
            per_game=row["byGame"].setdefault(game_id,{
                "date":day,"shotsOnGoal":0,"ownedGoals":0,"sourceUrls":set()})
            if per_game["date"]!=day:
                raise ValueError("One NHL game ID has conflicting PBP dates")
            per_game["shotsOnGoal"]+=1
            per_game["ownedGoals"]+=goal
            if event.get("sourceUrl"):
                per_game["sourceUrls"].add(event["sourceUrl"])
    return {z:{"shotsOnGoal":r["shotsOnGoal"],"ownedGoals":r["ownedGoals"],
               "gameIds":sorted(r["gameIds"]),"sourceUrls":sorted(r["sourceUrls"]),
               "byGame":[{"gameId":gid,"date":r["byGame"][gid]["date"],
                          "shotsOnGoal":r["byGame"][gid]["shotsOnGoal"],
                          "ownedGoals":r["byGame"][gid]["ownedGoals"],
                          "sourceUrls":sorted(r["byGame"][gid]["sourceUrls"])}
                         for gid in sorted(r["byGame"],
                             key=lambda value:(r["byGame"][value]["date"],value))]}
            for z,r in sorted(zones.items())}


def reconcile_player_sog_by_game(appearances,events,player_id):
    """Require every dated shooter PBP SOG count to equal its official boxscore row."""
    boxscore={}
    duplicate=False
    for item in appearances if isinstance(appearances,list) else []:
        if not isinstance(item,dict):
            duplicate=True
            continue
        gid=str(item.get("gameId") or "")
        shots=item.get("shotsOnGoal")
        if not gid or gid in boxscore or type(shots) is not int or shots<0:
            duplicate=True
            continue
        boxscore[gid]=shots
    pbp={gid:0 for gid in boxscore}
    for event in events:
        gid=str(event.get("gameId") or "")
        if (gid in pbp and str(event.get("shooterId"))==str(player_id)
                and event.get("type") in ON_NET):
            pbp[gid]+=1
    complete=bool(boxscore) and not duplicate and all(
        pbp.get(gid,0)==shots for gid,shots in boxscore.items())
    mismatches=[
        {"gameId":gid,"boxscoreShotsOnGoal":shots,
         "pbpShooterOnNetEvents":pbp.get(gid,0)}
        for gid,shots in boxscore.items() if pbp.get(gid,0)!=shots]
    return {"pbpBoxscoreSogReconciled":complete,
            "pbpOnNetShotsByGame":pbp,
            "boxscoreShotsOnGoalByGame":boxscore,
            "pbpBoxscoreSogMismatches":mismatches}



def reconcile_dated_pressure_with_official_pbp(
        pressure, events, player_id, slate_date, pbp_verified_game_ids):
    """Bind SOURCE-REPORTED dated SOG totals to their actual appearance IDs.

    Some NHL-era archive receipts keep one SOG value per appearance in
    recentAppearanceShots while appearances[i].shotsOnGoal is null. This is a
    data shape mismatch, NOT absence of verified goal-route pressure.

    Recover the value only when the original ordered source observations
    independently match every official game PBP shooter-on-net event. A
    mismatch, unverified game, conflicting value, or unobserved appearance
    is NEVER filled or presumed zero. Caller stores a NEW source receipt,
    preserving the original evidence unchanged. No G11 verdict is assigned.
    """
    if not isinstance(pressure, dict):
        return None, {"reason":"NO_SOURCE_PRESSURE"}
    appearances=pressure.get("appearances")
    counts=pressure.get("recentAppearanceShots")
    if (not isinstance(appearances,list) or not appearances
        or not isinstance(counts,list) or len(counts)!=len(appearances)
        or any(type(n) is not int or n<0 for n in counts)):
        return None, {"reason":"NO_ALIGNED_APPEARANCE_SHOT_COUNTS"}
    seen=set()
    normalized=[]
    pbp_games={str(x) for x in pbp_verified_game_ids}
    event_dates={}
    for event in events:
        gid=str(event.get("gameId") or "")
        day=str(event.get("date") or "")[:10]
        if gid and len(day)==10:
            event_dates.setdefault(gid,set()).add(day)
    for row, count in zip(appearances,counts):
        if not isinstance(row,dict):
            return None, {"reason":"INVALID_SOURCE_APPEARANCE"}
        gid=str(row.get("gameId") or "")
        day=str(row.get("date") or "")[:10]
        url=row.get("sourceUrl")
        shots=row.get("shotsOnGoal")
        if (not gid or gid in seen or gid not in pbp_games
            or len(day)!=10 or day>=slate_date
            or not isinstance(url,str)
            or url != f"https://api-web.nhle.com/v1/gamecenter/{gid}/boxscore"
            or event_dates.get(gid)!={day}
            or (shots is not None and (type(shots) is not int or shots!=count))):
            return None, {"reason":"UNVERIFIED_OR_CONFLICTING_SOURCE_APPEARANCE",
                          "gameId":gid}
        seen.add(gid)
        normalized.append({**row,"shotsOnGoal":count})
    reconciled=reconcile_player_sog_by_game(normalized,events,player_id)
    if reconciled.get("pbpBoxscoreSogReconciled") is not True:
        return None, {"reason":"OFFICIAL_PBP_AND_BOXSCORE_SHOTS_DISAGREE",
                      "mismatches":reconciled.get("pbpBoxscoreSogMismatches",[])[:8]}
    return normalized, {
        **reconciled,
        "sourceReportedShotsAlignedToOfficialAppearanceGameIds":True,
        "historicalPbpGameDatesVerified":True,
        "sourceCountsValidatedAgainstOfficialPbpEveryGame":True,
        "newZeroShotAppearancesInvented":False,
        "originalAppearanceRowsWereFullyDetailed":all(
            type(row.get("shotsOnGoal")) is int for row in appearances),
    }


async def collect_history(client, con, snapshot, slate_date, stage,
                          max_games=8):
    """Collect the full available pre-slate season PBP source pool.

    G4 shot-mechanism research and G9 defensive peer comparisons keep searching
    the current season's dated NHL PBP for every league club; they are no longer
    cut off at an arbitrary 16-game window. The player's own goal-credit,
    pressure, appearance and shift inputs remain restricted to the original
    latest eight target-team games. Expanding source discovery must NOT widen
    those original recent-player samples or invent missing observations.
    """
    target_teams=sorted({t for g in snapshot["games"] for t in (g["away"],g["home"])})
    league_teams=sorted(TEAM_SLUGS)
    season_start=str(int(slate_date[:4]) if int(slate_date[5:7])>=9 else int(slate_date[:4])-1)
    season=season_start+str(int(season_start)+1)
    errors=[];schedule_errors=[]
    sem=asyncio.Semaphore(8)
    async def team_games(team):
        async with sem:
            try:
                payload=await client.get(f"club-schedule-season/{team}/{season}")
                games=payload["data"].get("games",[])
                past=[g for g in games if str(g.get("gameDate",""))<slate_date
                      and g.get("gameState") in ("OFF","FINAL")]
                past.sort(key=lambda g:str(g.get("gameDate","")))
                return team,past,None
            except Exception as exc:
                return team,[],f"{type(exc).__name__}: {exc}"
    responses=await asyncio.gather(*(team_games(t) for t in league_teams))
    target_ids={};coverage_ids={};game_meta={};mechanism_target_ids=set()
    for team,games,err in responses:
        if err:
            schedule_errors.append({"team":team,"error":err})
            continue
        # A longer independently sampled G9 defense cohort cannot silently
        # widen G7/G10/G12 recent-player history or invent extra appearances.
        recent_target_ids={str(g["id"]) for g in games[-max_games:]
                           if g.get("id")} if team in target_teams else set()
        for g in games:
            if not g.get("id"):
                continue
            gid=str(g["id"])
            coverage_ids[gid]=str(g.get("gameDate"))
            if team in target_teams:
                mechanism_target_ids.add(gid)
            if gid in recent_target_ids:
                target_ids[gid]=str(g.get("gameDate"))
            away=g.get("awayTeam") or {}
            home=g.get("homeTeam") or {}
            game_meta[gid]={
                "homeTeamId":str(home["id"]) if home.get("id") is not None else None,
                "awayTeamId":str(away["id"]) if away.get("id") is not None else None,
                "homeAbbrev":home.get("abbrev"),
                "awayAbbrev":away.get("abbrev")}
    sem=asyncio.Semaphore(8)
    async def one(game_id,played):
        async with sem:
            try:
                raw=await client.play_by_play(game_id)
                return game_id,extract_events(raw,game_id,played),None
            except Exception as exc:
                return game_id,[],f"{type(exc).__name__}: {exc}"
    results=await asyncio.gather(*(one(gid,played) for gid,played in coverage_ids.items()))
    coverage_events=[];pbp_errors=[]
    for game_id,rows,err in results:
        if err:
            pbp_errors.append({"gameId":game_id,"error":err})
        else:
            coverage_events.extend(rows)
    # Distinguish an independently fetched PBP with zero goals from no PBP
    # at all. A failed source must not count as a reconciled zero appearance.
    pbp_verified_ids={str(gid) for gid,rows,err in results if err is None}
    target_events=[e for e in coverage_events if str(e["gameId"]) in target_ids]
    # G4 archetype evidence uses the full already-retrieved official PBP
    # window for today's clubs. Only action type is extended: G7/G10/G11,
    # appearance zeros, recent own-route pressure and goal reconciliation
    # retain their original recent-eight-game inputs without modification.
    mechanisms_by_shooter={}
    mechanism_event_counts={"targetTeamPbpShotEvents":0,
                            "targetTeamPbpEventsWithAction":0,
                            "targetTeamPbpEventsWithoutAction":0}
    for event in coverage_events:
        if str(event["gameId"]) in mechanism_target_ids:
            mechanisms_by_shooter.setdefault(str(event["shooterId"]),[]).append(event)
            mechanism_event_counts["targetTeamPbpShotEvents"]+=1
            if isinstance(event.get("shotType"),str) and event["shotType"].strip():
                mechanism_event_counts["targetTeamPbpEventsWithAction"]+=1
            else:
                mechanism_event_counts["targetTeamPbpEventsWithoutAction"]+=1

    # Continue G4 research with a second independently attributed provider.
    # Its season archive is joined to the official NHL schedule and current
    # eligible player IDs. It supplements shot-mechanism evidence only; it
    # cannot replace official appearance, recent-pressure or goal-credit data.
    target_player_ids={
        str(player["id"])
        for game in snapshot["games"]
        for team in (game["away"],game["home"])
        for player in (game.get("rosters",{}).get(team) or {}).get("data",{}).get("players",[])
        if player.get("id") is not None
    }
    moneypuck_mechanisms,moneypuck_coverage = (
        await collect_moneypuck_shot_mechanisms(
            slate_date,coverage_ids,mechanism_target_ids,target_player_ids
        )
    )
    for player_id,events in moneypuck_mechanisms.items():
        mechanisms_by_shooter.setdefault(str(player_id),[]).extend(events)

    target_game_meta={gid:game_meta[gid] for gid in target_ids if gid in game_meta}
    # Only target-club games contribute to the candidate's actual appearances,
    # goal credits, pressure samples and historical defensive shift receipts.
    boxscore_receipts=await collect_sampled_boxes(
        client,con,snapshot,slate_date,stage,target_ids,target_events,
        pbp_verified_game_ids=pbp_verified_ids & set(target_ids))
    shift_receipts=await collect_shift_coverage(
        target_ids,target_events,target_game_meta)
    # G9 uses every club's independently sampled recent PBP attempts to build
    # a true league peer comparison; it never treats one-off opponents as a
    # six-game defensive sample.
    coverage_receipts=make_coverage(
        con,snapshot,slate_date,stage,coverage_events,game_meta,shift_receipts)
    g11_pressure_reconciled=0
    g11_appearance_source_verified=0
    g11_appearance_source_unresolved=0
    for game in snapshot["games"]:
        for team in (game["away"],game["home"]):
            roster=(game.get("rosters",{}).get(team) or {}).get("data",{}).get("players",[])
            for player in roster:
                pid=player["id"]
                # Use the paired, source-verified boxscore/PBP appearance list.
                # The later pooled shot collector must not replace this with
                # undated aggregate counts or invent zero-shot appearances.
                pressure_rows=con.execute("""SELECT evidence_id,payload FROM evidence
                    WHERE slate_date=? AND stage=? AND game_id=? AND player_id=?
                      AND kind='PLAYER_PRESSURE'
                    ORDER BY observed_at DESC, rowid DESC""",
                    (slate_date,stage,str(game["id"]),str(pid))).fetchall()
                pressure_data={}
                original_pressure_evidence_id=None
                for pressure_row in pressure_rows:
                    candidate_data=json.loads(pressure_row["payload"])
                    if (isinstance(candidate_data.get("recentAppearanceShots"),list)
                        and isinstance(candidate_data.get("appearances"),list)):
                        pressure_data=candidate_data
                        original_pressure_evidence_id=pressure_row["evidence_id"]
                        break
                appearance_rows=pressure_data.get("appearances") or []
                appearance_ids=[str(x.get("gameId") or "") for x in appearance_rows]
                appearance_id_set=set(appearance_ids)
                sample_events=[e for e in target_events
                               if str(e.get("gameId")) in appearance_id_set]
                own_mechanisms=mechanism_events(
                    mechanisms_by_shooter.get(str(pid),[]),pid,slate_date)
                if own_mechanisms:
                    mechanism_source_urls=sorted({
                        event["sourceUrl"] for event in own_mechanisms
                        if event.get("sourceUrl")
                    })
                    mechanisms={"sourceType":MECHANISM_SOURCE,"playerId":str(pid),
                        "slateDate":slate_date,"events":own_mechanisms,
                        "sourceUrls":mechanism_source_urls,
                        "providerCoverage":{
                            "officialNhlPbpEvents":sum(
                                event.get("sourceType",MECHANISM_SOURCE_NHL)==MECHANISM_SOURCE_NHL
                                for event in own_mechanisms),
                            "moneypuckEvents":sum(
                                event.get("sourceType")==MECHANISM_SOURCE_MP
                                for event in own_mechanisms),
                        },
                        "providersRemainSeparatelyIdentified":True,
                        "shotOriginIsNotArchetype":True,
                        "setupDependenceNotInferred":True}
                    ingest(con,{"evidence_id":_versioned_receipt_id(
                            f"multi-provider-mechanism-{slate_date}-{stage}-{game['id']}-{pid}",
                            mechanisms),
                        "slate_date":slate_date,"stage":stage,"game_id":game["id"],
                        "player_id":pid,"kind":"PLAYER_SHOT_MECHANISM",
                        "source_url":mechanism_source_urls[0],
                        "observed_at":datetime.now(timezone.utc).isoformat(),
                        "payload":mechanisms})
                source_urls_by_game={
                    gid:sorted({e["sourceUrl"] for e in sample_events
                                if str(e.get("gameId"))==gid and e.get("sourceUrl")})
                    for gid in appearance_ids if gid}
                # Join independently dated NHL boxscore count arrays only
                # after verifying every source game and NHL PBP total.
                # The original unmodified pressure receipt remains persisted.
                verified_appearances,source_review=reconcile_dated_pressure_with_official_pbp(
                    pressure_data,sample_events,pid,slate_date,pbp_verified_ids)
                if verified_appearances is not None:
                    if any(row.get("shotsOnGoal") is None for row in appearance_rows):
                        verified_pressure={
                            **pressure_data,
                            "appearances":verified_appearances,
                            "sourceType":"OFFICIAL_NHL_BOXSCORE_PBP_DATED_PRESSURE_RECONCILED",
                            "sourceEvidenceId":original_pressure_evidence_id,
                            "sourceVerifiedAppearanceCount":len(verified_appearances),
                            "originalMissingShotFieldsRestoredFromSourceCountArray":True,
                            "independentOfficialPbpGameByGameReconciliation":True,
                            "noUnobservedGamesOrZeroShotsInvented":True,
                        }
                        urls=sorted({row["sourceUrl"] for row in verified_appearances})
                        ingest(con,{"evidence_id":_versioned_receipt_id(
                            f"nhl-verified-dated-pressure-{slate_date}-{stage}-{game['id']}-{pid}",
                            verified_pressure),
                          "slate_date":slate_date,"stage":stage,"game_id":game["id"],
                          "player_id":pid,"kind":"PLAYER_PRESSURE",
                          "source_url":urls[0],
                          "observed_at":datetime.now(timezone.utc).isoformat(),
                          "payload":verified_pressure})
                        g11_pressure_reconciled+=1
                    appearance_rows=verified_appearances
                    sog_reconciliation=source_review
                    g11_appearance_source_verified+=1
                else:
                    sog_reconciliation=reconcile_player_sog_by_game(
                        appearance_rows,sample_events,pid)
                    if appearance_rows:
                        g11_appearance_source_unresolved+=1
                sample_complete=bool(appearance_rows) and (
                    len(appearance_ids)==len(set(appearance_ids)) and
                    all(gid and gid in pbp_verified_ids and source_urls_by_game.get(gid)
                        for gid in appearance_ids) and
                    all(isinstance(x.get("date"),str) and x["date"][:10]<slate_date
                        for x in appearance_rows) and
                    sog_reconciliation["pbpBoxscoreSogReconciled"])
                # An on-net PBP event with no usable rink origin makes this
                # lane sample incomplete; it must never be treated as a zero.
                unmapped_onnet=sum(
                    1 for e in sample_events
                    if str(e.get("shooterId"))==str(pid) and e.get("type") in ON_NET
                    and not set(filter(None,(
                        conservative_zone(e.get("x"),e.get("y")),
                        detailed_shot_origin_zone(e.get("x"),e.get("y"))))))
                origins=measured_recent_shooter_origins(sample_events,pid)
                sample_urls=sorted({u for values in source_urls_by_game.values()
                                    for u in values})
                if appearance_rows and sample_urls:
                    origin_payload={"sourceType":"OFFICIAL_NHL_DATED_PBP_SHOOTER_ORIGIN",
                        "scope":"RECENT_PRE_SLATE_TARGET_CLUB_GAMES_ONLY",
                        "zoneCounts":origins,
                        "sampleAsOfSlateDate":slate_date,
                        "sampleGameIds":appearance_ids,
                        "sampleAppearanceCount":len(appearance_ids),
                        "sampleSourcesByGame":source_urls_by_game,
                        "sampleCoverageComplete":sample_complete and unmapped_onnet==0,
                        "sampleIncludesActualZeroShotAppearances":True,
                        "unclassifiedOnNetShots":unmapped_onnet,
                        **sog_reconciliation,
                        "sourceUrls":sample_urls,
                        "rinkBinsApproximateNotNhlEdgePolygons":True,
                        "historicalOwnGoalCreditOnly":True,
                        "notTonightGoalPrediction":True}
                    ingest(con,{"evidence_id":_versioned_receipt_id(
                            f"nhl-pbp-own-origins-{slate_date}-{stage}-{game['id']}-{pid}",
                            origin_payload),
                        "slate_date":slate_date,"stage":stage,"game_id":game["id"],
                        "player_id":pid,"kind":"PLAYER_RECENT_ORIGIN",
                        "source_url":sample_urls[0],
                        "observed_at":datetime.now(timezone.utc).isoformat(),
                        "payload":origin_payload})

    errors=schedule_errors+pbp_errors
    return {"historicalGames":len(target_ids),"shotEvents":len(target_events),
            "G4MechanismEventAudit":mechanism_event_counts,
            "coveragePeerGames":len(coverage_ids),
            "coveragePeerTeams":len(league_teams),
            "coveragePeerEvents":len(coverage_events),
            "G9IndependentPeerHistoryWindow":"ALL_PRE_SLATE_CURRENT_SEASON_GAMES",
            "G9IndependentPeerHistoryGames":len(coverage_ids),
            "playerRecentHistoryWindowUnchanged":max_games,
            "G4OfficialPbpMechanismSourceWindow":"ALL_PRE_SLATE_TARGET_TEAM_GAMES",
            "G4OfficialPbpMechanismSourceGames":len(mechanism_target_ids),
            "G4MultiProviderMechanismResearch":{
                "officialNhlPbpGames":len(mechanism_target_ids),
                "moneyPuck":moneypuck_coverage,
                "sourceFailureIsNotGateElimination":True,
                "providerEventsRemainSeparatelyIdentified":True,
            },
            "G4MechanismEventsDoNotExtendRecentScoringPressure":True,
            "G11OwnDatedPressureSourceReconciliation":{
                "verifiedSourceAppearanceSamples":g11_appearance_source_verified,
                "completedPreviouslyUndetailedPressureReceipts":g11_pressure_reconciled,
                "unresolvedSourceAppearanceSamples":g11_appearance_source_unresolved,
                "requiresExactBoxscorePbpShotsByNhlGameId":True,
                "doesNotIssueGateVerdicts":True,
                "doesNotInventZeroShotGames":True,
            },
            # Ephemeral in-process handoff. The driver POPs this before
            # writing run JSON; no extra raw league-wide events are persisted.
            # This pre-slate official PBP pool is also suitable for a fair
            # independently observed goalie-to-goalie shot-origin comparison.
            "_goaliePeerPbpEvents":coverage_events,
            "coveragePeerFetchFailures":len(pbp_errors),
            "teamScheduleSources":len(league_teams)-len(schedule_errors),
            "errors":errors,"goalieIdentityEvents":sum(e["goalieId"] is not None for e in target_events),
            "anatomicalGoalieWeaknessVerified":False,
            "boxscoreGoalLogReconciliation":boxscore_receipts,
            "defensiveCoverage":coverage_receipts,
            "historicalDefensiveShiftCoverage":{
                k:v for k,v in shift_receipts.items() if k!='byDefendingTeamId'},
            "G9PeerSampleIsLeagueWide":True,
            "candidateRecentLogsExcludeNonTargetPeerGames":True}

