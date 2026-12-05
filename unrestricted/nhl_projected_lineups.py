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

ROTOWIRE = "https://www.rotowire.com/hockey/nhl-lineups.php"

NICKNAMES = {"CBJ":"blue jackets","VGK":"golden knights","TOR":"maple leafs","UTA":"mammoth"}


def norm(value):
    value = value.replace("’","'").replace("‘","'").replace("ʼ","'")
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
    skaters, goalies, assignments = [], [], []
    forward_unit = defense_unit = 0
    for p in b.paragraphs[start[0]+1:]:
        if re.search(r"^(?:scratched|injured|status report)\b",p,re.I) or p.lower().endswith("projected lineup"):
            break
        names = re.split(r"\s+(?:--|—|–|-)\s+",p)
        if len(names)==3 and not goalies and forward_unit<4:
            forward_unit += 1
            unit = f"F{forward_unit}"
            skaters += names
            assignments.extend((name,unit) for name in names)
        elif len(names)==2 and not goalies and defense_unit<3:
            defense_unit += 1
            unit = f"D{defense_unit}"
            skaters += names
            assignments.extend((name,unit) for name in names)
        elif len(names)==1:
            goalies += names
        else:
            return None
    if (len(skaters)!=18 or len(set(map(norm,skaters)))!=18
            or forward_unit!=4 or defense_unit!=3 or not 1<=len(goalies)<=2):
        return None
    return skaters, goalies, assignments

def roster_index(data):
    entries = [p for kind in ("forwards","defensemen","goalies") for p in data.get(kind,[])]
    names = {}
    for p in entries:
        n=norm(native_name(p))
        names[n]=None if n in names else p
    return names


def projected_markdown(text, games, slate_day, as_of):
    """Read published projections only when game, date, start and all units agree."""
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
            skaters, assignments = [], []
            forward_units, defense_units = set(), set()
            for number, line in re.findall(r"(?m)^([1-4])\. (.+)$",sections[0]):
                names = re.split(r"\s+(?:--|—|–|-)\s+",line.strip())
                if len(names)==3 and number in {"1","2","3","4"}:
                    unit=f"F{number}"
                    forward_units.add(number)
                elif len(names)==2 and number in {"1","2","3"}:
                    unit=f"D{number}"
                    defense_units.add(number)
                else:
                    continue
                skaters.extend(names)
                assignments.extend((name,unit) for name in names)
            if (len(skaters)!=18 or len(set(map(norm,skaters)))!=18
                    or forward_units!={"1","2","3","4"} or defense_units!={"1","2","3"}):
                break
            projections.append((skaters,starters,assignments))
        if len(projections)==2:
            found[str(g["game_id"])]=projections
    return found



def _rotowire_blocks(html, slate_day):
    """Parse RotoWire's dated NHL daily lineup page into game/team structures.

    RotoWire is the lineup authority for both Expected (projected) and
    Confirmed states. No NHL editorial projections or third-party alternative
    projections are used as substitutes.
    """
    from bs4 import BeautifulSoup
    from datetime import datetime
    soup=BeautifulSoup(html,"html.parser")
    text=soup.get_text("\n",strip=True)
    # RotoWire page displays its own date near the page heading. Require exact
    # slate date before any lineup content can be consumed.
    month=datetime.strptime(slate_day,"%Y-%m-%d").strftime("%B")
    day=str(int(slate_day[8:10]))
    if not re.search(r"Starting NHL lineups for "+re.escape(month)+r"\\s+"+re.escape(day)+r"(?:,|\\b)",text,re.I):
        raise ValueError("RotoWire lineup page date does not match requested slate")
    teams={"ANA":"anaheim ducks","BOS":"boston bruins","BUF":"buffalo sabres",
      "CAR":"carolina hurricanes","CBJ":"columbus blue jackets","CGY":"calgary flames",
      "CHI":"chicago blackhawks","COL":"colorado avalanche","DAL":"dallas stars",
      "DET":"detroit red wings","EDM":"edmonton oilers","FLA":"florida panthers",
      "LAK":"los angeles kings","MIN":"minnesota wild","MTL":"montreal canadiens",
      "NJD":"new jersey devils","NSH":"nashville predators","NYI":"new york islanders",
      "NYR":"new york rangers","OTT":"ottawa senators","PHI":"philadelphia flyers",
      "PIT":"pittsburgh penguins","SEA":"seattle kraken","SJS":"san jose sharks",
      "STL":"st louis blues","TBL":"tampa bay lightning","TOR":"toronto maple leafs",
      "UTA":"utah mammoth","VAN":"vancouver canucks","VGK":"vegas golden knights",
      "WPG":"winnipeg jets","WSH":"washington capitals"}
    # RotoWire's game blocks are identified by NHL team abbreviations in
    # matchup headings. Parse the visible DOM rather than article text from
    # other publishers.
    blocks={}
    for node in soup.find_all(["section","div"]):
        raw=node.get_text("\\n",strip=True)
        if len(raw)<80: continue
        codes=re.findall(r"(?<![A-Z])([A-Z]{3})(?![A-Z])",raw[:300])
        pair=[]
        for code in codes:
            if code in teams and code not in pair: pair.append(code)
            if len(pair)==2: break
        if len(pair)!=2: continue
        # Keep the smallest matching container to avoid nested duplicate blocks.
        if any(set(pair)<=set(v.get("teams",[])) and len(v.get("text",""))<=len(raw) for v in blocks.values()):
            continue
        key="-".join(pair)
        blocks[key]={"teams":pair,"text":raw,"node":node}
    return blocks,teams


def _parse_rotowire_team(block, team, team_names):
    """Return goalie, expected/confirmed status and explicit PP units for a team."""
    from bs4 import BeautifulSoup
    node=block["node"]
    # Scope via team name in the source block; retain visible text in order.
    raw=node.get_text("\\n",strip=True)
    lines=[re.sub(r"\\s+"," ",x).strip() for x in raw.splitlines() if x.strip()]
    # A team section begins after its full team name and record.
    nickname=team_names[team].split()[-1]
    starts=[i for i,line in enumerate(lines) if nickname.lower() in line.lower()]
    if not starts:
        raise ValueError(f"RotoWire team section missing for {team}")
    start=starts[0]
    section=lines[start:]
    goalie=None; status=None; pp=None; players=[]
    for line in section:
        if status is None and line in ("Expected","Confirmed"):
            status=line.upper()
            continue
        if goalie is None and status is None and len(line.split())>=2 and not any(
            marker in line.upper() for marker in ("LINE","O/U","INJURIES","POWER PLAY")):
            goalie=line
        if line=="POWER PLAY #1": pp=1; continue
        if line=="POWER PLAY #2": pp=2; continue
        if line=="INJURIES": pp=None; break
        m=re.match(r"^(?:C|LW|RW|LD|RD)\\s+(.+)$",line)
        if m and pp in (1,2):
            players.append((m.group(1),f"PP{pp}"))
    if not goalie or status not in ("EXPECTED","CONFIRMED"):
        raise ValueError(f"RotoWire goalie/status missing for {team}")
    # PP unit names alone are not the full EV lineup; only explicitly listed
    # skaters can be joined. The parser will not fabricate line combinations.
    return goalie,status,players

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
        if (a not in SLUGS or h not in SLUGS or game.get("game_state") not in {"FUT","PRE"}
                or start_at >= datetime.fromisoformat(game["start_utc"].replace("Z","+00:00"))):
            return None,[],None
        source, html = daily, common
        projecting = [player_lines(html,t) for t in (a,h)] if matching_day else []
        failures=[]
        # A dated NHL.com article may cover only some matchups. Do not treat
        # the existence of that article as proof that other source paths are
        # unnecessary: recover each missing matchup independently.
        if not projecting or not all(projecting):
            if game["game_id"] in fallbacks:
                source, projecting = BTL, fallbacks[game["game_id"]]
            else:
                try:
                    btl = fetch_html(BTL)
                    recovered = projected_markdown(
                        btl, [game], day.isoformat(), datetime.now(timezone.utc)
                    )
                    if game["game_id"] in recovered:
                        source, projecting = BTL, recovered[game["game_id"]]
                    else:
                        failures.append("Between The Lines: dated matchup/lineup evidence incomplete")
                except (OSError, ValueError) as e:
                    failures.append(f"Between The Lines: {e}")
        if not projecting or not all(projecting):
            projecting=[]
            for page_kind in ("projected-lineups","game-preview"):
                candidate_source = f"https://www.nhl.com/news/{SLUGS[a]}-{SLUGS[h]}-{page_kind}-{stamp}"
                try:
                    candidate_html=fetch_html(candidate_source)
                    date_seen = article_day(candidate_html)
                    if not date_seen or not day-timedelta(days=1)<=date.fromisoformat(date_seen)<=day:
                        raise ValueError("undated or stale projected matchup page")
                    candidate_projection=[player_lines(candidate_html,t) for t in (a,h)]
                    if all(candidate_projection):
                        source, projecting = candidate_source, candidate_projection
                        break
                    failures.append(f"{page_kind}: projected skater census or line-unit assignment incomplete")
                except (OSError,ValueError) as e:
                    failures.append(f"{page_kind}: {e}")
            if not projecting or not all(projecting):
                return None,[],{"game_id":game["game_id"],"source":source,
                                "reason":"; ".join(failures) or "projected skater census incomplete"}
        teams={}
        try:
            for team,(skaters,goalies,assignments) in zip((a,h),projecting):
                roster_url=f"{NHL}/roster/{team}/current"
                lookup=roster_index(fetch_roster(roster_url))
                sk=[lookup.get(norm(name)) for name in skaters]
                starter=lookup.get(norm(goalies[0]))
                if (not all(sk) or not starter or starter.get("positionCode")!="G"
                        or any(p.get("positionCode")=="G" for p in sk)):
                    raise ValueError(f"{team}: cannot join full projected lineup to exact NHL player IDs; unmatched skaters={[name for name, p in zip(skaters, sk) if not p]}; projected starter={goalies[0]!r}; starter matched={bool(starter)}")
                unit_by_name={norm(name):unit for name,unit in assignments}
                if set(unit_by_name)!=set(map(norm,skaters)):
                    raise ValueError(f"{team}: projected line-unit assignment does not cover the complete skater census")
                teams[team]=(sk,starter,roster_url,unit_by_name)
        except (OSError,ValueError,KeyError,TypeError) as e:
            return None,[],{"game_id":game["game_id"],"source":source,"reason":str(e)}
        observed = utc_now()
        if datetime.fromisoformat(observed.replace("Z","+00:00")) >= datetime.fromisoformat(game["start_utc"].replace("Z","+00:00")):
            return None,[],{"game_id":game["game_id"],"source":source,"reason":"collection crossed puck cutoff"}
        attrs={"mode":"projected","source":source,"published_at":observed,"confirmed":False}
        sk_a,g_a,src_a,units_a=teams[a]
        sk_h,g_h,src_h,units_h=teams[h]
        g={**game,**attrs,"away_goalie":g_a["id"],"home_goalie":g_h["id"],
           "away_skater_ids":[p["id"] for p in sk_a],"home_skater_ids":[p["id"] for p in sk_h]}
        ps=[{**attrs,"game_id":game["game_id"],"team":team,"player_id":p["id"],
             "player":native_name(p),"goalie":opp,"shoots":p.get("shootsCatches"),
             "projected_unit":unit_by_name[norm(native_name(p))],
             "projected_units":["EV:"+unit_by_name[norm(native_name(p))]],
             "unit_source":source,"unit_published_at":observed,
             "identity_source":url}
            for team,opp,players,url,unit_by_name in
            [(a,g_h["id"],sk_a,src_a,teams[a][3]),(h,g_a["id"],sk_h,src_h,teams[h][3])]
            for p in players]
        return g,ps,None

    with ThreadPoolExecutor(max_workers=3) as pool:
        for g,ps,issue in pool.map(one,capture["official_schedule"]):
            if g:
                result.append(g)
                rows.extend(ps)
            if issue:
                issues.append(issue)
    return result,rows,issues
