"""Goal-only unrestricted route evidence. Historical concessions are patterns, not rates.
Selection requires independently evaluated recipient evidence; partial routes are retained.
CLI: python unrestricted_blender.py ledger.json roster.json YYYY-MM-DD
"""
import argparse
import collections as c
import json

def goal_zone(e):
    if e.get("goalZone"): return e["goalZone"].lower().replace(" ","_")
    if e.get("x") is None or e.get("y") is None: return None
    x,y=abs(float(e["x"])),abs(float(e["y"]))
    return "crease" if x>=82 and y<=9 else "inner_slot" if x>=65 and y<=15 else "outer_slot" if x>=45 and y<=23 else "wide" if x>=45 else "high"

def historical_evidence(ledger, slate_date):
    own,goalies,defenses=(c.defaultdict(list) for _ in range(3))
    for e in ledger["historicalOfficialPbpEvents"]:
        if e.get("type")!="goal" or not e.get("date") or e["date"]>=slate_date or e.get("credited") is False or not e.get("shooterId"): continue
        if e.get("published_at") and e["published_at"][:10]>=slate_date: continue
        m=ledger["historicalGameMeta"].get(str(e["gameId"]),ledger["historicalGameMeta"].get(e["gameId"],{}))
        a,h,t=map(str,(m.get("awayTeamId"),m.get("homeTeamId"),e.get("ownerTeamId")))
        opponent=h if t==a and a!="None" else a if t==h and h!="None" else None
        r=dict(e,goalZone=goal_zone(e))
        own[str(e["shooterId"])].append(r)
        if e.get("goalieId") and not e.get("emptyNet"): goalies[str(e["goalieId"])].append(r)
        if opponent: defenses[opponent].append(r)
    return own,goalies,defenses

def compare(goal,register,fields):
    out=[]
    for e in register:
        def norm(v): return str(v).strip().lower().replace(" ","_")
        supported=[k for k in fields if goal.get(k) is not None and e.get(k) is not None and norm(goal[k]) and norm(goal[k])==norm(e[k])]
        if supported: out.append({"event":e,"supported":supported})
    return out

def creators(e):
    return {str(v) for v in (e.get("creatorIds") or [e.get("assist1PlayerId"),e.get("assist2PlayerId")]) if v is not None}

def route_value(goal, field):
    return "_".join(str(goal.get(field) or "").strip().lower().replace("_", " ").split())

def evaluate(ledger,roster,slate_date):
    own,goalies,defenses=historical_evidence(ledger,slate_date)
    rows=[]
    def norm(v): return str(v).strip().lower().replace(" ","_")
    def peers(p):
        return [q for q in roster if q["team"]==p["team"] and str(q["goalie"])==str(p["goalie"]) and str(q["player_id"])!=str(p["player_id"])]
    for p in roster:
        pid,g=str(p["player_id"]),str(p["goalie"])
        opponent=p.get("opponent_team_id",p.get("opponentTeamId"))
        routes=[]
        for e in own[pid]:
            routes.append({"goal":e,"goalie_witnesses":compare(e,goalies[g],("goalZone","goalieTarget","delivery","finishingAction")),"defense_witnesses":compare(e,defenses[str(opponent)],("opportunityOrigin","defensiveBreakdown"))})
        for r in routes:
            e=r["goal"]
            partners=[q for q in peers(p) if str(q["player_id"]) in creators(e)]
            same_unit=[q for q in partners if p.get("projected_unit") is not None and str(p["projected_unit"]).strip() and p["projected_unit"]==q.get("projected_unit")]
            competitors=[]
            for q in peers(p):
                for v in own[str(q["player_id"])]:
                    shared=creators(e)&creators(v)
                    if shared and e.get("delivery") and v.get("delivery") and norm(e["delivery"])==norm(v["delivery"]):
                        competitors.append({"player":q["player"],"shared_creators":sorted(shared),"goal":v})
            r["projected_creators"]=[q["player"] for q in partners]
            r["same_unit_creators"]=[q["player"] for q in same_unit]
            r["competitors"]=competitors
            # Experimental hypothesis, not verified future ownership.
            r["recipient_supported"]=bool(same_unit or e.get("selfCreated") is True or norm(e.get("delivery")) in ("self_recovery","own_rebound","self_created"))
            # Keep evidence dimensions separate: missing evidence is not negative evidence.
            r["goalie_patterns"]=[w["supported"] for w in r["goalie_witnesses"]]
            r["defense_patterns"]=[w["supported"] for w in r["defense_witnesses"]]
            # Do not promote historical creator overlap without present deployment.
            r["joint_goalie"]=any("finishingAction" in w["supported"] and ("goalZone" in w["supported"] or "goalieTarget" in w["supported"]) for w in r["goalie_witnesses"])
            r["joint_defense"]=any({"opportunityOrigin","defensiveBreakdown"}<=set(w["supported"]) for w in r["defense_witnesses"])
            r["aligned"]=bool(r["recipient_supported"] and r["joint_goalie"] and r["joint_defense"])
            r["competition_status"]="contested" if competitors else "no_documented_competitor"
            r["evidence_status"]="supported_hypothesis" if r["aligned"] else "partial" if r["goalie_witnesses"] or r["defense_witnesses"] else "unknown"
        rows.append({"game_id":p.get("game_id",p.get("gameId")), "team":p["team"],"player":p["player"],"player_id":pid,"goalie":g,"opponent_team_id":opponent,"routes":routes,"recipient_status":"projected_candidate" if any(r["aligned"] for r in routes) else "unresolved"})
    return rows

def game_key(row):
    if row.get("game_id") is not None:
        return str(row["game_id"])
    if str(row.get("team")).isdigit() and str(row.get("opponent_team_id")).isdigit():
        return "|".join(sorted((str(row["team"]),str(row["opponent_team_id"]))))
    return None

def select_core(rows):
    candidates=[]
    for row in rows:
        supported=[]
        for route in row["routes"]:
            if not route["aligned"]:
                continue
            rivals=[]
            role_reversals=[]
            for other in rows:
                if other["player_id"]==row["player_id"] or other["team"]!=row["team"] or other["goalie"]!=row["goalie"]:
                    continue
                for rival in other["routes"]:
                    if not rival["aligned"]:
                        continue
                    shared=set(route["same_unit_creators"]) & set(rival["same_unit_creators"])
                    a,b=route["goal"],rival["goal"]
                    fields=("goalZone","delivery","finishingAction")
                    same=all(route_value(a,k) and route_value(a,k)==route_value(b,k) for k in fields)
                    reversed_roles = (str(other["player_id"]) in creators(a)
                                      and str(row["player_id"]) in creators(b))
                    if reversed_roles:
                        role_reversals.append(other["player"])
                    if shared or same or reversed_roles:
                        rivals.append(other["player"])
            route["reversed_role_rivals"]=sorted(set(role_reversals))
            route["aligned_rivals"]=sorted(set(rivals))
            route["competition_status"]="contested" if rivals else "no_documented_aligned_rival"
            supported.append(route)
        if supported:
            candidates.append(dict(row, supported_routes=supported))
    groups=c.defaultdict(list)
    unidentified=[]
    for row in candidates:
        key=game_key(row)
        if key is None:
            unidentified.append(row)
        else:
            groups[key].append(row)
    survivors=candidates
    unresolved=[{"game":k,"players":[r["player"] for r in v]} for k,v in groups.items() if len(v)>1]
    # Preserve the unrestricted pool; no exclusivity veto or exact-size veto.
    core=[]
    remaining=list(survivors)
    while remaining and len(core)<3:
        def evidence(row):
            # Compare distinct route evidence, not goal frequency.
            return max((len(set(w["supported"])) for r in row["supported_routes"] for w in r["goalie_witnesses"]),default=0)
        best=max(evidence(r) for r in remaining)
        tied=[r for r in remaining if evidence(r)==best]
        if len(tied)>1:
            break
        winner=tied[0]
        core.append(winner)
        remaining=[r for r in remaining if r["player_id"] != winner["player_id"]]
    return {"survivors":survivors,"core":core,"qualified_count":len(candidates),
            "boundary_tie":bool(remaining and len(core)<3),"unresolved_games":unresolved,
            "missing_game_identity":[r["player"] for r in unidentified],"grade":None}

def grade_core(core,actual_scorer_ids_or_names):
    actual={str(v) for v in actual_scorer_ids_or_names}
    unique={str(r.get("player_id") or r["player"]):r for r in core}
    hits=sum(str(r["player"]) in actual or str(r.get("player_id")) in actual for r in unique.values())
    complete=len(core)==3 and len(unique)==3
    return {"grade":"WIN" if complete and hits==3 else "LOSS","hits":hits,"required_hits":3,"execution_complete":complete}

if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    for k in ("ledger","roster","date"):parser.add_argument(k)
    args=parser.parse_args()
    with open(args.ledger) as f: ledger=json.load(f)
    with open(args.roster) as f: roster=json.load(f)
    rows=evaluate(ledger,roster,args.date)
    print(json.dumps({"date":args.date,"evaluated":rows,**select_core(rows)},indent=2))
