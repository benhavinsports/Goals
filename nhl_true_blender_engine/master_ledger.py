"""Shared MoneyPuck profile ledger. Aggregate evidence only; never selects a Core."""
import csv, json, hashlib
from pathlib import Path
from datetime import datetime, timezone
from urllib.request import urlopen, Request
from zoneinfo import ZoneInfo

def build(directory, observed_at, season):
    profiles = {}
    for kind in ("goalies","skaters"):
        path = Path(directory)/f"{kind}.csv"
        raw = path.read_bytes()
        rows = csv.DictReader(raw.decode("utf-8-sig").splitlines())
        source_columns = rows.fieldnames or []
        by_id = {}
        prefix = "" if kind == "goalies" else "I_F_"
        for r in rows:
            if str(r["season"]) != str(season):
                raise ValueError("Wrong season")
            pid = str(r["playerId"])
            p = by_id.setdefault(pid, {"player_id":pid,"name":r["name"],"teams":[], "position":r["position"],"situations":{}, "source_rows":[]})
            # Preserve every published MoneyPuck column on the player card.
            # These are reference receipts only; gate decisions keep their existing evidence rules.
            p["source_rows"].append(dict(r))
            if r["team"] not in p["teams"]: p["teams"].append(r["team"])
            def n(key):
                value = r.get(key)
                return float(value) if value not in (None,"") else None
            metrics = {"games":n("games_played"),"goals":n(prefix+"goals"),"xgoals":n(prefix+"xGoals"),
                       **{d+"_goals":n(prefix+d+"DangerGoals") for d in ("low","medium","high")},
                       **{d+"_xgoals":n(prefix+d+"DangerxGoals") for d in ("low","medium","high")},
                       "rebounds":n(prefix+"rebounds"),"rebound_goals":n(prefix+"reboundGoals")}
            p["situations"].setdefault(r["situation"], {})[r["team"]] = metrics
        profiles[kind]={"sha256":hashlib.sha256(raw).hexdigest(),"source_columns":source_columns,"players":by_id}
    return {"schema_version":1,"observed_at":observed_at,"season":season,
            "source":"https://moneypuck.com/data.htm","scope":"Season aggregates, not tonight's projections. Danger categories are not anatomical zones; archetype and handedness require independent evidence.",**profiles}

def load(path, slate_day):
    data=json.loads(Path(path).read_text())
    if datetime.fromisoformat(data["observed_at"]).astimezone(ZoneInfo("America/New_York")).date().isoformat() > slate_day:
        raise ValueError("Future ledger snapshot")
    return data

def main():
    import argparse
    p=argparse.ArgumentParser()
    p.add_argument("--directory",default="data/moneypuck")
    p.add_argument("--output",default="site/data/master-ledger.json")
    p.add_argument("--download",action="store_true")
    a=p.parse_args()
    now=datetime.now(ZoneInfo("America/New_York"))
    season=now.year if now.month>=9 else now.year-1
    directory=Path(a.directory); directory.mkdir(parents=True,exist_ok=True)
    if a.download:
        for kind in ("goalies","skaters"):
            url=f"https://moneypuck.com/moneypuck/playerData/seasonSummary/{season}/regular/{kind}.csv"
            with urlopen(Request(url,headers={"User-Agent":"NHL-True-Blender/1.0"}),timeout=45) as r:
                (directory/f"{kind}.csv").write_bytes(r.read())
    result=build(directory,now.isoformat(),season)
    out=Path(a.output); out.parent.mkdir(parents=True,exist_ok=True)
    out.write_text(json.dumps(result,allow_nan=False,separators=(",",":")))
    print({k:len(result[k]["players"]) for k in ("goalies","skaters")})

if __name__=="__main__": main()
