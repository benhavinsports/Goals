"""Unrestricted Blender, Nov 24 reconstruction. Input: pregame event ledger + projected roster JSON.
CLI: python unrestricted_blender.py ledger.json roster.json YYYY-MM-DD
Roster: list of {team,player,player_id,goalie,pp} (pp boolean).
Ledger: historicalOfficialPbpEvents and historicalGameMeta, as in archived replay.
"""
import argparse
import collections as c
import json

def goal_zone(event):
    x,y=abs(float(event["x"])),abs(float(event["y"]))
    return ("crease" if x>=82 and y<=9 else "inner_slot" if x>=65 and y<=15 else
            "outer_slot" if x>=45 and y<=23 else "wide" if x>=45 else "high")

def historical_evidence(ledger, slate_date):
    counts=c.defaultdict(c.Counter)
    league=c.defaultdict(c.Counter)
    own=c.defaultdict(c.Counter)
    routes=c.defaultdict(set)
    goalie_routes=c.defaultdict(set)
    for e in ledger["historicalOfficialPbpEvents"]:
        if e["date"]>=slate_date or e["type"] not in ("goal","shot-on-goal") or not e.get("goalieId") or e.get("x") is None or e.get("y") is None:
            continue
        a=goal_zone(e)
        g,t=str(e["goalieId"]),e["type"]
        counts[g,a][t]+=1
        league[a][t]+=1
        if t!="goal": continue
        p=str(e["shooterId"])
        own[p][a]+=1
        m=ledger["historicalGameMeta"].get(e["gameId"])
        v=str(e.get("situationCode",""))
        if not m or len(v)!=4 or not v.isdigit(): continue
        i,j=(int(v[1]),int(v[2])) if str(e["ownerTeamId"])==str(m["awayTeamId"]) else (int(v[2]),int(v[1]))
        r=("EV" if i==j else "PP" if i>j else "SH",a)
        routes[p].add(r)
        goalie_routes[g].add(r)
    return counts,league,own,routes,goalie_routes

def vulnerable_zones(g,counts,league):
    weak=set()
    for a,l in league.items():
        n=sum(counts[g,a].values())
        k=counts[g,a]["goal"]
        rn=sum(l.values())-n
        rk=l["goal"]-k
        if n and rn and rk and k/n>rk/rn: weak.add(a)
    return weak

def evaluate(ledger, roster, slate_date):
    counts,league,own,routes,goalie_routes=historical_evidence(ledger,slate_date)
    rows=[]
    for p in roster:
        g,pid=str(p["goalie"]),str(p["player_id"])
        weak=vulnerable_zones(g,counts,league)
        aligned={r for r in routes[pid]&goalie_routes[g] if r[1] in weak and (r[0]=="EV" or (r[0]=="PP" and p["pp"]))}
        score=max((own[pid][r[1]] for r in aligned),default=0)
        rows.append(dict(team=p["team"],player=p["player"],goalie=g,weak_zones=";".join(sorted(weak)),aligned_routes=";".join(":".join(r) for r in sorted(aligned)),own_route_goals=score))
    return rows

def select_core(rows):
    candidates=sorted((r for r in rows if r["own_route_goals"]>0),key=lambda r:-r["own_route_goals"])
    # Stable input order for ties mirrors the Nov 24 replay. Disclose a tie at the selection boundary.
    boundary_tie=len(candidates)>3 and candidates[2]["own_route_goals"]==candidates[3]["own_route_goals"]
    return {"core":candidates[:3] if len(candidates)>=3 else [],"qualified_count":len(candidates),"boundary_tie":boundary_tie,"grade":None}

def grade_core(core,actual_scorer_ids_or_names):
    if len(core)!=3: return {"grade":"INCOMPLETE","hits":None}
    hits=sum(r["player"] in actual_scorer_ids_or_names for r in core)
    return {"grade":"WIN" if hits==3 else "LOSS","hits":hits}

if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ledger")
    parser.add_argument("roster")
    parser.add_argument("date")
    args=parser.parse_args()
    with open(args.ledger) as f: ledger=json.load(f)
    with open(args.roster) as f: roster=json.load(f)
    rows=evaluate(ledger,roster,args.date)
    print(json.dumps({"date":args.date,"evaluated":rows,**select_core(rows)},indent=2))
