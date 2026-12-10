"""Reusable official historical evidence cache; never caches today's lineups or selections."""
import os, json, hashlib
from pathlib import Path
from datetime import datetime, timezone, timedelta
from tempfile import NamedTemporaryFile

def path_for(kind, url):
    root=os.environ.get("BLENDER_EVIDENCE_CACHE")
    if not root: return None
    return Path(root)/kind/(hashlib.sha256(url.encode()).hexdigest()+".json")

def read(kind,url,max_age_days):
    path=path_for(kind,url)
    if path is None: return None
    try:
        entry=json.loads(path.read_text())
        stamp=datetime.fromisoformat(entry["retrieved_at"])
        age=datetime.now(timezone.utc)-stamp
        if entry["url"]==url and timedelta(0)<=age<timedelta(days=max_age_days):
            return entry["payload"]
    except (OSError,ValueError,KeyError,TypeError):
        pass
    return None

def write(kind,url,payload):
    path=path_for(kind,url)
    if path is None: return
    path.parent.mkdir(parents=True,exist_ok=True)
    entry={"url":url,"retrieved_at":datetime.now(timezone.utc).isoformat(),"payload":payload}
    with NamedTemporaryFile(mode="w",encoding="utf-8",dir=path.parent,delete=False) as f:
        json.dump(entry,f,ensure_ascii=True)
        temp=Path(f.name)
    temp.replace(path)
