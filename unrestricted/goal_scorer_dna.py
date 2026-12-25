"""Pregame Goal Scorer DNA v1 adapter. Independent, non-publishing selector."""
import argparse
import collections as C
from collections import defaultdict
from datetime import datetime
from hashlib import sha256
import json
from pathlib import Path
import re

from .goal_scorer_dna_rules import align, resolve, assemble
from .core_contract import core_size_allowed
from .ledger_handoff import available_review_fields

VERSION = "goal-scorer-dna-v1"
def tm(x): return datetime.fromisoformat(x.replace('Z','+00:00'))
def norm(x):
    if not isinstance(x,str):return ''
    y=re.sub(r'[^a-z0-9]+','_',x.strip().lower()).strip('_')
    return {'snap_shot':'snap','wrist_shot':'wrist','slap_shot':'slap','wraparound':'wrap_around','sh':'pk','deflected':'deflection','tip_in':'deflection'}.get(y,y) if y not in ('unknown','none','pending','unverified','na','n_a') else ''
dims=['shooterArchetype','shooterHandedness','finishingAction','edgeArea','strength','goalieTarget','opportunityOrigin','defensiveBreakdown']
def get(x,k):return str(x[k]) if x.get(k) not in (None,'') else ''
def idkey(x):return get(x,'gameId'),get(x,'eventId'),get(x,'shooterId'),get(x,'goalieId')
def route(x,ct):
    return (get(x,'date'),idkey(x),ct,tuple(norm(x.get(k)) for k in dims))
def profiles(routes):
    s,g=C.defaultdict(list),C.defaultdict(list)
    for r in routes:
        if all(r[1]) and r[0]:
            s[r[1][2]].append(r);g[r[1][3]].append(r)
    return s,g
def eligible_history(x,asof,date,gids):
    return (not x.get('emptyNet') and all(idkey(x)) and x.get('date') and
            x['date']<date and get(x,'gameId') not in gids and x.get('published_at') and
            tm(x['published_at'])<=asof)
def rich_history(d,cutoff,date,gids):
    p=d.get('permanent_player_profiles',{}).get('verified_goal_event_ledger',[])
    for x in p:
        if eligible_history(x,cutoff,date,gids):
            yield x


def published_routes(permanent, cutoff, date, game_ids):
    # A published card's coordinates or an orphan area label alone don't
    # establish an exact shooting lane. Keep the remaining verified dimensions.
    for row in permanent.get("verified_goal_event_ledger", []):
        if not row.get("source") or not eligible_history(row, cutoff, date, game_ids):
            continue
        row = available_review_fields(row, cutoff)
        fields = {}
        if not row.get("edgeAreaSource"):
            fields["edgeArea"] = None
        if row.get("shooterHandednessPublishedAt") and tm(row["shooterHandednessPublishedAt"]) > cutoff:
            fields["shooterHandedness"] = None
        yield {**row, **fields}

def route_join(records):
    # Merge complementary fields only on the exact same game/event/scorer/goalie.
    rows=C.defaultdict(list)
    for x,ct,conflict in records:
        if all(idkey(x)): rows[idkey(x)].append((x,ct,set(conflict)))
    for k,es in sorted(rows.items()):
        dates={get(x,'date') for x,_,_ in es if x.get('date')}
        if len(dates)!=1: continue
        d=next(iter(dates))
        cts={ct for _,ct,_ in es if ct}
        vals=[]
        for name in dims:
            r={norm(x.get(name)) for x,_,_ in es if norm(x.get(name))}
            vals.append(next(iter(r)) if len(r)==1 and not any(name in cs for _,_,cs in es) else '')
        yield d,k,next(iter(cts)) if len(cts)==1 else '',tuple(vals)
def conflict_fields(x):
    return ({p.get('field') for p in (x.get('field_conflicts') or []) if isinstance(p,dict) and not p.get('resolved')}
            | set(x.get('ledgerRejectedLegacyFields') or {}))
def archive_routes(d,asof,date,gids):
    h=(x for x in d.get('historicalOfficialPbpEvents',[]) if x.get('type')=='goal' and x.get('credited') and eligible_history(x,asof,date,gids))
    inputs=[]
    for x in list(h)+list(rich_history(d,asof,date,gids)):
        x = available_review_fields(x, asof)
        if x.get('shooterHandednessPublishedAt') and tm(x['shooterHandednessPublishedAt'])>asof:
            x={**x,'shooterHandedness':None}
        inputs.append((x,get(x,'againstTeamId'),conflict_fields(x)))
    return route_join(inputs)


def evaluate(ledger, roster, ranks, *, eligible_pairs=None, shared_history=None, evidence_only=False):
    """Compare DNA and native results on the identical pregame input bundle."""
    date = ledger["slate"]["date"]
    cutoff = tm(ledger["as_of"])
    games = {str(g["game_id"]): g for g in ledger["games"]}
    if (ranks.get("engine") != "unrestricted-g0-g10" or ranks.get("date") != date
        or ranks.get("as_of") != ledger["as_of"] or not ranks.get("pregame")
        or not games or len(games) != len(ledger["games"])
        or any(g["date"] != date or tm(g["start_utc"]) <= cutoff for g in games.values())
        or {str(g["game_id"]) for g in ranks["games"]} != set(games)):
        raise ValueError("DNA requires the same verifiable pregame inputs and native trace")
    trace=ranks['gate_trace']
    baseline_winners={str(g):str(pid) for g,pid in ranks['matchup_survivors']}
    baseline_core=sorted((str(r['game_id']),str(r['player_id'])) for r in ranks['core'])
    # The same G0 attacking direction and G1 roster, then the native G2/G3 checks.
    target={str(r['game_id']):r for r in trace['G0']['records'] if r.get('attacking_side') and r.get('target_goalie')}
    eligible={(str(r['game_id']),str(p)):r['team'] for r in trace['G1']['records']
              if r.get('team') for p in r.get('eligible_player_ids',[]) }
    stage=lambda name:{(str(r['game_id']),str(r['player_id'])) for r in trace[name]['records']
                       if r.get('game_id') and r.get('player_id') and r.get('decision')=='PASS'}
    stable=eligible.keys() if shared_history is not None else eligible.keys() & stage('G2') & stage('G3')
    if eligible_pairs is not None:
        stable &= eligible_pairs
    history=shared_history if shared_history is not None else profiles(archive_routes(ledger,cutoff,date,games))
    scorer_hist, goalie_hist=history
    units=defaultdict(lambda:defaultdict(dict))
    for d in ledger.get('deployments',[]):
        g=str(d.get('game_id')); team=d.get('team'); player=str(d.get('player_id')); unit=d.get('unit') or ''
        if (g not in games or eligible.get((g,player))!=team or d.get('date')!=date
            or not d.get('source') or not d.get('published_at') or tm(d['published_at'])>cutoff):
            continue
        if d.get('mode') not in ('projected','confirmed') or d.get('role') not in ('finisher','shared_finisher'):
            continue
        strength=norm(unit.split(':')[0])
        if strength not in ('ev','pp','pk'):
            continue
        units[g,team,player][strength][unit]={"unit":unit,"source":d['source'],
                "published_at":d['published_at'],"status":d['mode'],
                "projection_is_not_confirmed_creation":True}
    by_game=defaultdict(dict); count=0
    g4=stage('G4'); g8=stage('G8')
    for gid,pid in sorted(stable):
        if gid not in target:
            continue
        game=games[gid]; team=eligible[gid,pid]; tgt=target[gid]
        if team==game['home_team']:
            goalie, defending=str(game['away_goalie']),game['away_team']
        elif team==game['away_team']:
            goalie, defending=str(game['home_goalie']),game['home_team']
        else:
            raise AssertionError("G1 player has inconsistent team")
        assert goalie==str(tgt['target_goalie'])
        count+=1
        access={k:list(v.values()) for k,v in units[gid,team,pid].items()}
        routes=align(scorer_hist.get(pid,()),goalie_hist.get(goalie,()),access,
                     player=pid,goalie=goalie,game=gid,date=date,defending_team=defending,slate_games=games)
        if routes:
            by_game[gid][pid]=routes
            for row in routes:
                row.update({"attacking_team":team,"defending_team":defending,"target_goalie":goalie,
                    "native_G4":(gid,pid) in g4,"native_G8":(gid,pid) in g8,
                    "alternate_route_not_a_native_gate_pass":(gid,pid) not in g8})
    picks, explanations=({}, {}) if evidence_only else resolve(games,by_game,baseline_winners)
    assert all((gid,pid) in eligible for gid,pid in picks.items())
    core=(assemble(picks,core_size_allowed) if picks!=baseline_winners else baseline_core)
    fingerprint = sha256(json.dumps([ledger, roster], sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()).hexdigest()
    if ranks.get("input_sha256", fingerprint) != fingerprint:
        raise ValueError("Native output input fingerprint differs")
    files = ("goal_scorer_dna.py", "goal_scorer_dna_rules.py", "goal_scorer_dna_selection.py", "ledger_dna_context.py", "run_g0_g10.py")
    return {
        "experiment": VERSION, "publishable": False, "date": date, "as_of": ledger["as_of"],
        "mode": ranks["mode"], "input_sha256": fingerprint,
        "baseline_run_id": ranks.get("run_id"), "games": sorted(games),
        "implementation_sha256": {f: sha256(Path(__file__).with_name(f).read_bytes()).hexdigest() for f in files},
        "baseline_g9": sorted(baseline_winners.items()), "baseline_core": baseline_core,
        "dna_g9": sorted(picks.items()), "dna_core": core, "evaluated_post_g3": count,
        "evidence": by_game, "decisions": explanations,
    }


def write(result, output):
    with output.open("x", encoding="utf-8") as f:
        json.dump(result, f, sort_keys=True, indent=2)
        f.write("\n")


def main():
    from .run_g0_g10 import run
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ledger", type=Path)
    parser.add_argument("roster", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        parser.error("choose a new output file")
    ledger, roster = (json.loads(f.read_text()) for f in (args.ledger, args.roster))
    write(evaluate(ledger, roster, run(ledger, roster, ledger["slate"]["date"])), args.output)


if __name__ == "__main__":
    main()
