"""Exact NHL pregame playing roster, not a projected line or current depth chart."""
from datetime import datetime, date
from hashlib import sha256
import html
import base64
import re
from urllib.request import Request
from .nhl_official_inputs import open_public
from .nhl_projected_lineups import norm, native_name

def roster_url(game):
    day=date.fromisoformat(game["date"])
    y=day.year if day.month>=7 else day.year-1
    return f"https://www.nhl.com/scores/htmlreports/{y}{y+1}/RO{str(game['game_id'])[-6:]}.HTM"

def fetch_playing_roster(url):
    with open_public(Request(url, headers={"User-Agent":"Mozilla/5.0","Accept":"text/html"}),timeout=8) as response:
        if response.geturl()!=url:
            raise ValueError("NHL roster redirected")
        raw=response.read(1_000_001)
        if len(raw)>1_000_000: raise ValueError("NHL roster exceeds size limit")
        return raw

def _text(s):
    return " ".join(html.unescape(re.sub(r"<[^>]*>", " ",s)).split())

def _instant(value):
    t=datetime.fromisoformat(value.replace("Z","+00:00"))
    if t.tzinfo is None: raise ValueError("Missing timezone")
    return t

def parse_playing_roster(raw,game,catalog,observed):
    if not isinstance(raw,bytes) or _instant(observed)>=_instant(game["start_utc"]):
        raise ValueError("Playing roster not observed BEFORE puck drop")
    if game.get("game_state","PRE") not in {"PRE","FUT"}:
        raise ValueError("Playing roster game not pregame")
    page=raw.decode("utf-8","replace")
    gid=str(game["game_id"])
    day=date.fromisoformat(game["date"])
    names=[game["away_team"],game["home_team"]]
    logos=[v.upper() for v in re.findall(r"logoc([a-z]+)\.gif",page,re.I) if v.lower()!="nhl"]
    if logos!=names or f"Game {gid[-4:]}" not in _text(page) or f"{day.strftime('%B')} {day.day}, {day.year}" not in _text(page):
        raise ValueError("NHL playing roster matchup/date mismatch")
    # Require final report structure and both full 18-skater/2-goalie rosters.
    if not re.search(r'<tr id="Scratches"',page,re.I):
        raise ValueError("Official playing roster preliminary or missing scratch section")
    shape=re.compile(r"<tr[^>]*>\s*<td[^>]*>(\d+)</td>\s*<td[^>]*>([A-Z]+)</td>\s*<td[^>]*>(.*?)</td>\s*</tr>",re.I|re.S)
    body=page.split('<tr id="Scratches"',1)[0]
    rows=shape.findall(body)
    if len(rows)!=40 or any(sum(p.upper()=="G" for _,p,_ in rows[i:i+20])!=2 for i in (0,20)):
        raise ValueError("Official playing roster not fully registered")
    receipt={"game_id":gid,"date":game["date"],"source":roster_url(game),"observed_at":observed,"source_sha256":sha256(raw).hexdigest(),"source_payload_base64":base64.b64encode(raw).decode("ascii"),"status":"OFFICIAL_DRESSED_COMPLETE","teams":{}}
    for team,segment in zip(names,(rows[:20],rows[20:])):
        by_name={}
        for key in ("forwards","defensemen","goalies"):
            for p in catalog[team].get(key,[]):
                by_name.setdefault(norm(native_name(p)),[]).append((str(p["id"]),key))
        skaters=[];goalies=[]
        for number,pos,label in segment:
            name=norm(re.sub(r"\s*\([AC]\)\s*$","",_text(label),flags=re.I))
            match=by_name.get(name,[])
            if len(match)!=1: raise ValueError("Official dressed identity unresolved: "+team+"/"+name)
            pid,kind=match[0]
            if (pos.upper()=="G")!=(kind=="goalies"): raise ValueError("Official dressed position mismatch")
            (goalies if pos.upper()=="G" else skaters).append(pid)
        if len(set(skaters))!=18 or len(set(goalies))!=2: raise ValueError("Duplicate player on official playing roster")
        receipt["teams"][team]={"dressed_skater_ids":sorted(skaters),"dressed_goalie_ids":sorted(goalies)}
    return receipt
