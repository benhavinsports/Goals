"""V3 paper runner; run from repository root with python -m unrestricted.v3.cli."""
import argparse, json
from datetime import datetime, timezone
from pathlib import Path
from .v3 import run
from .reasoner import LocalReasoner

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--model",required=True)
    p.add_argument("--date",required=True)
    p.add_argument("--archive",type=Path)
    p.add_argument("--as-of")
    p.add_argument("--size",type=int,default=3)
    p.add_argument("--output",type=Path,required=True)
    a=p.parse_args()
    if a.archive:
        if not a.as_of: p.error("Archived evidence requires historical --as-of")
        games=json.loads(a.archive.read_text())
        cutoff=a.as_of
    else:
        from .collect import collect
        games=collect(a.date)
        cutoff=datetime.now(timezone.utc).isoformat()
    result=run(games,LocalReasoner(a.model),cutoff,a.size)
    result["date"]=a.date
    a.output.parent.mkdir(parents=True,exist_ok=True)
    with a.output.open("x") as f: json.dump(result,f,indent=2)
    print(json.dumps({"core":result["core"],"complete":result["complete"],
                      "omissions":result["omissions"]},indent=2))

if __name__=="__main__": main()
