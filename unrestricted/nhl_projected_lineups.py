"""Dated NHL.com projected lineup intake; never promotes projections to confirmed."""
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo
import re
import unicodedata

try:
    from .nhl_official_inputs import NHL, official_json, utc_now
    from .nhl_recap_evidence import Body, SLUGS, official_recap
except ImportError:
    from nhl_official_inputs import NHL, official_json, utc_now
    from nhl_recap_evidence import Body, SLUGS, official_recap

BTL = "https://www.betweenthelineshockey.com/tonight.md"

NICKNAMES = {"CBJ":"blue jackets","VGK":"golden knights","TOR":"maple leafs","UTA":"mammoth"}


def norm(value):
    value = unicodedata.normalize("NFKD", value).encode("ascii", errors="ignore").decode()
    return re.sub(r"[^a-z0-9]+", " ", value.lower()).strip()


def native_name(p):
    return p["firstName"]["default"] + " " + p["lastName"]["default"]


def article_day(html):
    matches = re.findall(r'class="nhl-c-article__date"[^>]*>\s*<time datetime="(\d{4}-\d\d-\d\d)',html)
    return matches[0] if len(matches)==1 else None


def player_lines(html, team):
    tag = NICKNAMES.get(team,SLUGS.get(team,"").rsplit("-",1)[-1])
    b = Body()
    b.feed(html)
    start = [i for i,p in enumerate(b.paragraphs) if norm(p) == tag+" projected lineup"]
    if len(start)!=1:
        return None
    skaters, goalies = [], []
    for p in b.paragraphs[start[0]+1:]:
        if re.search(r"^(?:scratched|injured|status report)\b",p,re.I) or p.lower().endswith("projected lineup"):
            break
        names = re.split(r"\s+(?:--|—|–|-)\s+",p)
        if len(names)>1 and not goalies:
            skaters += names
        elif len(names)==1:
            goalies += names
        else:
            return None
    if len(skaters)!=18 or len(set(map(norm,skaters)))!=18 or not 1<=len(goalies)<=2:
        return None
    return skaters, goalies


def roster_index(data):
    entries = [p for kind in ("forwards","defensemen","goalies") for p in data.get(kind,[])]
    names = {}
    for p in entries:
        n=norm(native_name(p))
        names[n]=None if n in names else p
    return names


def projected_markdown(text, games, slate_day, as_of):
    """Read published projections only when game, date and scheduled start agree."""
    if not re.search(r"(?m)^# .+\(games dated "+re.escape(slate_day)+r"\)\s*$",text):
        return {}
    stamps = re.findall(r"(?m)^- (?:Lineups and injuries|Starting goalies) updated: (\d{4}-\d\d-\d\d \d\d:\d\d:\d\d) UTC",text)
    if len(stamps)!=2:
        return {}
    observed = [datetime.fromisoformat(s).replace(tzinfo=timezone.utc) for s in stamps]
    if any(t>as_of or t.astimezone(ZoneInfo("America/New_York")).date().isoformat()!=slate_day for t in observed):
        return {}
    blocks = re.split(r"(?m)^## ",text)[1:]
    found={}
    for g in games:
        a,h=(g[f"{s}_team"] for s in ("away","home"))
        if not all(t in SLUGS for t in (a,h)):
            continue
        matchup = SLUGS[a].replace("-"," ")+" at "+SLUGS[h].replace("-"," ")
        pieces=[block for block in blocks if norm(block.splitlines()[0])==norm(matchup)]
        if len(pieces)!=1:
            continue
        block=pieces[0]
        local=datetime.fromisoformat(g["start_utc"].replace("Z","+00:00")).astimezone(ZoneInfo("America/New_York"))
        if f"Game date and time: {local:%Y-%m-%d %H:%M}" not in block:
            continue
        goalies=re.findall(r"(?m)^- (.+?) \(([A-Z]{3})\), (?:Confirmed|Unconfirmed)\b",block)
        projections=[]
        for team in (a,h):
            starters=[name for name,code in goalies if code==team]
            sections=[section for section in re.split(r"(?m)^### ",block)[1:]
                      if norm(section.splitlines()[0])==norm(SLUGS[team].replace("-"," "))]
            if len(sections)!=1 or len(starters)!=1:
                break
            skaters=[]
            for line in re.findall(r"(?m)^[1-4]\. (.+)$",sections[0]):
                skaters.extend(re.split(r"\s+(?:--|—|–|-)\s+",line.strip()))
            if len(skaters)!=18 or len(set(map(norm,skaters)))!=18:
                break
            projections.append((skaters,starters))
        if len(projections)==2:
            found[str(g["game_id"])]=projections
    return found


def projected_games(capture, fetch_html=official_recap, fetch_roster=official_json):
    day = date.fromisoformat(capture["date"])
    season = day.year if day.month>=9 else day.year-1
    daily = f"https://www.nhl.com/news/nhl-lineup-projections-{season}-{(season+1)%100:02d}-season"
    stamp = f"{day.strftime('%B').lower()}-{day.day}-{day.year}"
    start_at = datetime.now(timezone.utc)
    issues, result, rows = [], [], []
    try:
        common = fetch_html(daily)
    except (OSError, ValueError):
        common = ""
    matching_day = article_day(common) == day.isoformat()
    fallbacks = {}
    if not matching_day:
        try:
            btl = fetch_html(BTL)
            fallbacks = projected_markdown(btl,capture["official_schedule"],day.isoformat(),datetime.now(timezone.utc))
        except (OSError,ValueError):
            pass
    def one(game):
        a,h = (game[f"{side}_team"] for side in ("away","home"))
        if (not a in SLUGS or not h in SLUGS or game.get("game_state") not in {"FUT","PRE"}
                or start_at >= datetime.fromisoformat(game["start_utc"].replace("Z","+00:00"))):
            return None,[],None
        source, html = daily, common
        projecting = [player_lines(html,t) for t in (a,h)] if matching_day else []
        if (not projecting or not all(projecting)) and game["game_id"] in fallbacks:
            source, projecting = BTL, fallbacks[game["game_id"]]
        if not projecting or not all(projecting):
            source = f"https://www.nhl.com/news/{SLUGS[a]}-{SLUGS[h]}-game-preview-{stamp}"
            try:
                html=fetch_html(source)
                date_seen = article_day(html)
                if not date_seen or not day-timedelta(days=1)<=date.fromisoformat(date_seen)<=day:
                    raise ValueError("undated or stale projected matchup preview")
                projecting = [player_lines(html,t) for t in (a,h)]
            except (OSError,ValueError) as e:
                return None,[],{"game_id":game["game_id"],"source":source,"reason":str(e)}
        if not all(projecting):
            return None,[],{"game_id":game["game_id"],"source":source,"reason":"projected skater census incomplete"}
        teams={}
        try:
            for team,(skaters,goalies) in zip((a,h),projecting):
                roster_url=f"{NHL}/roster/{team}/current"
                lookup=roster_index(fetch_roster(roster_url))
                sk=[lookup.get(norm(name)) for name in skaters]
                starter=lookup.get(norm(goalies[0]))
                if (not all(sk) or not starter or starter.get("positionCode")!="G"
                        or any(p.get("positionCode")=="G" for p in sk)):
                    raise ValueError(f"{team}: cannot join full projected lineup to exact NHL player IDs; unmatched skaters={[name for name, p in zip(skaters, sk) if not p]}; projected starter={goalies[0]!r}; starter matched={bool(starter)}")
                teams[team]=(sk,starter,roster_url)
        except (OSError,ValueError,KeyError,TypeError) as e:
            return None,[],{"game_id":game["game_id"],"source":source,"reason":str(e)}
        observed = utc_now()
        if datetime.fromisoformat(observed.replace("Z","+00:00")) >= datetime.fromisoformat(game["start_utc"].replace("Z","+00:00")):
            return None,[],{"game_id":game["game_id"],"source":source,"reason":"collection crossed puck cutoff"}
        attrs={"mode":"projected","source":source,"published_at":observed,"confirmed":False}
        sk_a,g_a,src_a=teams[a]
        sk_h,g_h,src_h=teams[h]
        g={**game,**attrs, "away_goalie":g_a["id"],"home_goalie":g_h["id"],
           "away_skater_ids":[p["id"] for p in sk_a],"home_skater_ids":[p["id"] for p in sk_h]}
        ps=[{**attrs,"game_id":game["game_id"],"team":team,"player_id":p["id"],
             "player":native_name(p),"goalie":opp,"shoots":p.get("shootsCatches"),
             "identity_source":url} for team,opp,players,url in [(a,g_h["id"],sk_a,src_a),(h,g_a["id"],sk_h,src_h)] for p in players]
        return g,ps,None
    with ThreadPoolExecutor(max_workers=3) as pool:
        for g,ps,issue in pool.map(one,capture["official_schedule"]):
            if g:
                result.append(g)
                rows.extend(ps)
            if issue:
                issues.append(issue)
    return result,rows,issues
