"""Matchup-dated BSR lineup observations, supplementary only. No scoring inputs."""
from datetime import datetime, date
from hashlib import sha256
from html.parser import HTMLParser
import re
import unicodedata
from urllib.request import Request
from zoneinfo import ZoneInfo

try:
    from .nhl_official_inputs import open_public
    from .nhl_recap_evidence import SLUGS
except ImportError:
    from nhl_official_inputs import open_public
    from nhl_recap_evidence import SLUGS

BSR = "https://bettorscoutingreport.com/nhl/game/"
TZ = ZoneInfo("America/New_York")
UNITS = {**{f"EV:F{i}": 3 for i in range(1, 5)}, **{f"EV:D{i}": 2 for i in range(1, 4)}}

def secondary_url(game):
    return f"{BSR}{game['date']}_{SLUGS[game['away_team']]}_at_{SLUGS[game['home_team']]}/lines-stats"

def norm(name):
    return re.sub(r"[^a-z0-9]", "", unicodedata.normalize("NFKD", name).encode("ascii","ignore").decode().lower())

def parse_time(value):
    return datetime.fromisoformat(value.replace("Z","+00:00"))

class Node:
    def __init__(self, tag="", attrs=()):
        self.tag=tag; self.attrs=dict(attrs); self.children=[]
    def find(self, tag, cls=None):
        out=[]
        for child in self.children:
            if isinstance(child,Node):
                if child.tag==tag and (cls is None or cls in child.attrs.get("class","").split()): out.append(child)
                out.extend(child.find(tag,cls))
        return out
    def text(self):
        return " ".join(" ".join(c.text() if isinstance(c,Node) else c for c in self.children).split())

class Page(HTMLParser):
    VOID={"area","base","br","col","embed","hr","img","input","link","meta","param","source","track","wbr"}
    def __init__(self):
        super().__init__(convert_charrefs=True);self.root=Node();self.stack=[self.root]
    def handle_starttag(self,tag,attrs):
        obj=Node(tag,attrs);self.stack[-1].children.append(obj)
        if tag not in self.VOID:self.stack.append(obj)
    def handle_endtag(self,tag):
        for i in range(len(self.stack)-1,0,-1):
            if self.stack[i].tag==tag:
                self.stack=self.stack[:i];break
    def handle_startendtag(self,tag,attrs):
        self.stack[-1].children.append(Node(tag,attrs))
    def handle_data(self,data):
        self.stack[-1].children.append(data)

def one(values, what):
    if len(values)!=1: raise ValueError(f"secondary {what} missing or duplicated")
    return values[0]

def fetch_secondary(url):
    with open_public(Request(url,headers={"User-Agent":"Mozilla/5.0 (compatible; NHL-True-Blender/1.0)","Accept":"text/html"}),20) as r:
        if r.geturl().rstrip("/")!=url.rstrip("/"): raise ValueError("secondary source redirected off exact dated matchup")
        raw=r.read(2_000_001)
        if len(raw)>2_000_000:raise ValueError("secondary source response too large")
        return raw

def parse_secondary(raw, game, observed):
    """Return only named even-strength units and dated source provenance."""
    clock=parse_time(observed); start=parse_time(game["start_utc"])
    if clock>=start or game.get("game_state") not in {"FUT","PRE"}:
        raise ValueError("secondary observation is not pregame")
    raw=raw.encode() if isinstance(raw,str) else raw
    doc=Page();doc.feed(raw.decode("utf-8","replace"));root=doc.root
    heading=one(root.find("header","lines-head"),"matchup header")
    away,home=game["away_team"],game["home_team"]
    names={norm(SLUGS[t]):t for t in (away,home)}
    expected=f"{SLUGS[away]} at {SLUGS[home]}"
    if norm(one(heading.find("h1"),"matchup name").text())!=norm(expected):raise ValueError("secondary matchup identity mismatch")
    et=start.astimezone(TZ)
    day=date.fromisoformat(game["date"])
    date_label=f"{day.strftime('%A, %B')} {day.day} · {et.hour%12 or 12}:{et.minute:02d} {'AM' if et.hour<12 else 'PM'} ET"
    if one(heading.find("p"),"dated start").text()!=date_label:raise ValueError("secondary matchup date/time mismatch")
    out={}
    for section in root.find("section","lines-team"):
        if not section.find("section","lines-group"):continue
        team=names.get(norm(one(section.find("h2"),"team name").text()))
        if not team or team in out:raise ValueError("secondary team identity mismatch")
        ps=[p.text() for p in section.children if isinstance(p,Node) and p.tag=="p"]
        stamps=[p for p in ps if p.startswith("Projected lineup updated ")]
        stamp=one(stamps,"team update timestamp").removeprefix("Projected lineup updated ")
        # Match page date across the New Year; reject dates after the actual observation.
        tm=datetime.strptime(f"{day.year} {stamp.removesuffix(' ET')}","%Y %b %d, %I:%M %p").replace(tzinfo=TZ)
        if tm.month==12 and day.month==1:tm=tm.replace(year=day.year-1)
        if not stamp.endswith(" ET") or tm>clock or tm>=start:raise ValueError("secondary source update is future/post-puck")
        units={};unavailable=[]
        for group in section.find("section","lines-group"):
            label=one(group.find("h3"),"unit label").text()
            m=re.fullmatch(r"(Line|Defensive Pair) ([1-4])",label)
            if not m:continue
            unit=f"EV:{'F' if m[1]=='Line' else 'D'}{m[2]}"
            if unit not in UNITS or unit in units:raise ValueError("invalid or duplicate secondary unit")
            players=[]; excluded=False
            for row in group.find("th","lines-player"):
                if row.attrs.get("scope")!="rowgroup":continue
                player=one(row.find("strong"),"player identity").text()
                labels=[x.text() for x in row.find("small")]
                role=one([x for x in labels if re.fullmatch(r"(?:LW|RW|C|LD|RD|D|F) · "+re.escape(label)+r"(?: / PP[12](?: & PP[12])?)?",x)],"listed player role")
                # Provider marks some listed combinations as containing an expected out;
                # do not assert a complete current unit from that conditional row.
                if any(re.search(r"\b(?:expected out|out|scratch|injured reserve)\b",x,re.I) for x in labels if x!=role):
                    excluded=True
                if not player:raise ValueError("secondary player missing")
                players.append(player)
            if not excluded and players and len(players)==UNITS[unit] and len({norm(p) for p in players})==len(players):
                units[unit]=players
            else: unavailable.append({"unit":unit,"reason":"expected out or incomplete explicit secondary lineup","listed":players})
        out[team]={"units":units,"unavailable_units":unavailable,"source":secondary_url(game),"published_at":tm.isoformat(),
                   "observed_at":observed,"source_sha256":sha256(raw).hexdigest(),"status":"PROJECTED"}
    if set(out)!={away,home}:raise ValueError("secondary page does not contain both scheduled teams")
    return out

def fill_missing_units(rows, source):
    """Only fill missing EV membership. Full exact names and primary anchors must agree."""
    eligible={};duplicate=set()
    for p in rows:
        key=norm(p["player"])
        if key in eligible:duplicate.add(key)
        eligible[key]=p
    # Exact same-team roster alias normalization, not fuzzy name search.
    first_aliases = ({"alex","alexander"},{"cam","cameron"},{"nick","nicholas"})
    def resolve(name):
        key=norm(name)
        if key in duplicate: return None
        if key in eligible: return eligible[key]
        parts=name.strip().split()
        if len(parts)<2:return None
        matches=[]
        for p in rows:
            pp=p["player"].strip().split()
            if len(pp)>1 and norm(" ".join(parts[1:]))==norm(" ".join(pp[1:])) and any({norm(parts[0]),norm(pp[0])}<=group for group in first_aliases):
                matches.append(p)
        return matches[0] if len(matches)==1 else None

    claimed={}
    by_unit={}
    source_names={}
    held=list(source.get("unavailable_units",[]))
    for unit,names in source["units"].items():
        resolved=[]
        for name in names:
            p=resolve(name)
            if not p:
                held.append({"unit":unit,"reason":"secondary player does not resolve to one eligible official identity","player":name})
                resolved=[];break
            resolved.append(p);source_names[(unit,p["player_id"])]=name
        if len(resolved)!=UNITS[unit] or len({p["player_id"] for p in resolved})!=UNITS[unit]:continue
        by_unit[unit]=resolved
        for p in resolved:claimed.setdefault(p["player_id"],set()).add(unit)
    added=[]
    for unit,candidates in by_unit.items():
        primary={p["player_id"] for p in rows if unit in p.get("projected_units",[])}
        ids={p["player_id"] for p in candidates}
        if len(primary)>=UNITS[unit]:continue
        if not primary<=ids or any(len(claimed[p["player_id"]])!=1 for p in candidates) or any(
            any(u.startswith("EV:") and u!=unit for u in p.get("projected_units",[])) for p in candidates):
            held.append({"unit":unit,"reason":"secondary membership conflicts with primary or is ambiguous","primary_ids":sorted(primary),"secondary_ids":sorted(ids)})
            continue
        for p in candidates:
            if p["player_id"] in primary:continue
            units=sorted(set(p.get("projected_units",[])+[unit]))
            p["projected_units"]=units
            p.setdefault("unit_source_by_unit",{})[unit]=source["source"]
            p.setdefault("unit_published_at_by_unit",{})[unit]=source["published_at"]
            p.setdefault("unit_secondary_receipts",{})[unit]={**{k:source[k] for k in ("source","published_at","observed_at","source_sha256","status")},
                "source_player_name":source_names[(unit,p["player_id"])],"official_player_name":p["player"]}
            p["projected_unit"]=units[0]
            p["unit_source"]=p["unit_source_by_unit"].get(units[0])
            p["unit_published_at"]=p["unit_published_at_by_unit"].get(units[0])
            added.append({"player_id":p["player_id"],"unit":unit,**p["unit_secondary_receipts"][unit]})
    return added,held


def merge_after_primary_ledger(ledger,roster,restore_primary):
    """Same-game Ledger observations get primary precedence before supplementation."""
    for p in roster:
        secondary=set(p.get("unit_secondary_receipts",{}))
        if not secondary:continue
        p["projected_units"]=[u for u in p.get("projected_units",[]) if u not in secondary]
        p["unit_source_by_unit"]={u:v for u,v in p.get("unit_source_by_unit",{}).items() if u not in secondary}
        p["unit_published_at_by_unit"]={u:v for u,v in p.get("unit_published_at_by_unit",{}).items() if u not in secondary}
        p.pop("unit_secondary_receipts",None)
        p["projected_unit"]=p["projected_units"][0] if p["projected_units"] else None
        p["unit_source"]=p["unit_source_by_unit"].get(p["projected_unit"])
        p["unit_published_at"]=p["unit_published_at_by_unit"].get(p["projected_unit"])
    primary_receipts=restore_primary()
    for g in ledger.get("games",[]):
        for source in g.get("secondary_lineup_receipts",[]):
            team=source["team"]
            try:
                if source["source"]!=secondary_url(g) or parse_time(source["observed_at"])>parse_time(ledger["as_of"]) or parse_time(source["observed_at"])>=parse_time(g["start_utc"]):
                    raise ValueError("not exact pregame source")
            except (KeyError,ValueError):
                source["assignments"]=[];source["conflicts"]=[{"reason":"secondary receipt not valid before puck"}];continue
            rows=[p for p in roster if str(p["game_id"])==str(g["game_id"]) and p["team"]==team]
            source["assignments"],source["conflicts"]=fill_missing_units(rows,source)
    return primary_receipts
