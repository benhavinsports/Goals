"""Dated NHL.com projected lineup intake; never promotes projections to confirmed."""
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
import re
import unicodedata

try:
    from .nhl_official_inputs import NHL, official_json, utc_now
    from .nhl_recap_evidence import Body, SLUGS, official_recap
except ImportError:
    from nhl_official_inputs import NHL, official_json, utc_now
    from nhl_recap_evidence import Body, SLUGS, official_recap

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
    def one(game):
        a,h = (game[f"{side}_team"] for side in ("away","home"))
        if (not a in SLUGS or not h in SLUGS or game.get("game_state") not in {"FUT","PRE"}
                or start_at >= datetime.fromisoformat(game["start_utc"].replace("Z","+00:00"))):
            return None,[],None
        source, html = daily, common
        projecting = [player_lines(html,t) for t in (a,h)] if matching_day else []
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
                    raise ValueError("cannot join full projected lineup to exact NHL player IDs")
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
