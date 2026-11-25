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
        supported=[k for k in fields if goal.get(k) is not None and e.get(k) is not None and norm(goal[k])==norm(e[k])]
        if supported: out.append({"event":e,"supported":supported})
    return out

def evaluate(ledger,roster,slate_date):
    own,goalies,defenses=historical_evidence(ledger,slate_date)
    rows=[]
    for p in roster:
        pid,g=str(p["player_id"]),str(p["goalie"])
        opponent=p.get("opponent_team_id",p.get("opponentTeamId"))
        routes=[]
        for e in own[pid]:
            routes.append({"goal":e,"goalie_witnesses":compare(e,goalies[g],("goalZone","goalieTarget","delivery","finishingAction")),"defense_witnesses":compare(e,defenses[str(opponent)],("opportunityOrigin","defensiveBreakdown"))})
        rows.append({"team":p["team"],"player":p["player"],"player_id":pid,"goalie":g,"opponent_team_id":opponent,"routes":routes,"recipient_status":"unresolved"})
    return rows

def select_core(rows):
    # No volume ranking, roster-order tiebreak, or forced count.
    # Do not mislabel partial historical matches as resolved predictions.
    return {"core": [r for r in rows if r.get("recipient_status")=="resolved"],"qualified_count":sum(r.get("recipient_status")=="resolved" for r in rows),"grade":None,"status":"recipient_decision_not_integrated"}

def grade_core(core,actual_scorer_ids_or_names):
    if not core:return {"grade":"INCOMPLETE","hits":None}
    hits=sum(r["player"] in actual_scorer_ids_or_names or r.get("player_id") in actual_scorer_ids_or_names for r in core)
    return {"grade":"WIN" if hits==len(core) else "LOSS","hits":hits}

if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    for k in ("ledger","roster","date"):parser.add_argument(k)
    args=parser.parse_args()
    with open(args.ledger) as f: ledger=json.load(f)
    with open(args.roster) as f: roster=json.load(f)
    rows=evaluate(ledger,roster,args.date)
    print(json.dumps({"date":args.date,"evaluated":rows,**select_core(rows)},indent=2))
