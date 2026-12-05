"""RotoWire projected lineup intake joined to official NHL player identities."""
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from html.parser import HTMLParser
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



class _RotoWireText(HTMLParser):
    BLOCKS = {"a", "br", "div", "li", "p", "section", "article",
              "h1", "h2", "h3", "h4", "span", "tr", "td", "th"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.lines = []
        self.parts = []
        self.skip = 0

    def flush(self):
        value = re.sub(r"\s+", " ", " ".join(self.parts)).strip()
        if value:
            self.lines.append(value)
        self.parts = []

    def handle_starttag(self, tag, attrs):
        if tag in {"script", "style", "noscript"}:
            self.skip += 1
        if tag in self.BLOCKS:
            self.flush()

    def handle_endtag(self, tag):
        if tag in self.BLOCKS:
            self.flush()
        if tag in {"script", "style", "noscript"} and self.skip:
            self.skip -= 1

    def handle_data(self, data):
        if not self.skip:
            self.parts.append(data)


ROSTER_UNAVAILABLE = {"OUT", "IR", "IR-LT", "IR-NR"}
INJURY_STATUSES = {"DTD", "OUT", "IR", "IR-LT", "IR-NR"}
POSITIONS = {"C", "LW", "RW", "LD", "RD"}


def _rotowire_blocks(html, slate_day):
    """Return dated visible RotoWire lineup text; never substitute NHL.com articles."""
    parser = _RotoWireText()
    parser.feed(html)
    parser.flush()
    lines = parser.lines
    day = date.fromisoformat(slate_day)
    expected = re.compile(
        rf"^starting nhl lineups for {re.escape(day.strftime('%B').lower())}\s+{day.day}\s+{day.year}$",
        re.I,
    )
    if not any(expected.match(norm(line)) for line in lines):
        raise ValueError(f"RotoWire lineup page is not dated {slate_day}")
    return lines


def _team_aliases(team):
    slug = SLUGS.get(team, "")
    parts = slug.split("-")
    aliases = {" ".join(parts), parts[-1] if parts else ""}
    if len(parts) >= 2:
        aliases.add(" ".join(parts[-2:]))
    return {norm(x) for x in aliases if x}


def _team_header_index(lines, team):
    aliases = _team_aliases(team)
    # Prefer the RotoWire team heading with its record, then fall back to the
    # team-name heading if the provider omits the record.
    for require_record in (True, False):
        found = [
            i for i, line in enumerate(lines)
            if any(norm(line).startswith(alias) for alias in aliases)
            and (not require_record or re.search(r"\(\s*\d+\s*-\s*\d+\s*-\s*\d+\s*\)", line))
        ]
        if len(found) == 1:
            return found[0]
        if len(found) > 1:
            return found[0]
    return None


def _split_injury_status(value):
    value = re.sub(r"\s+", " ", str(value or "")).strip()
    match = re.match(r"^(.*?)\s+(DTD|OUT|IR(?:-LT|-NR)?)$", value, re.I)
    if match:
        return match.group(1).strip(), match.group(2).upper()
    if value.upper() in INJURY_STATUSES:
        return "", value.upper()
    return value, None


def _parse_rotowire_team(section, team):
    """Parse one RotoWire team block: goalie status, PP units and injury tags."""
    status_index = next(
        (i for i, line in enumerate(section)
         if norm(line) in {"confirmed", "expected", "unknown"}),
        None,
    )
    if status_index is None or status_index == 0:
        raise ValueError(f"RotoWire did not publish a goalie/status row for {team}")
    goalie_name = section[status_index - 1].strip()
    if not goalie_name or norm(goalie_name) in {"power play 1", "power play 2", "injuries"}:
        raise ValueError(f"RotoWire goalie identity is missing for {team}")

    power_play = []
    injuries = {}
    current_unit = None
    in_injuries = False
    i = status_index + 1
    while i < len(section):
        line = section[i].strip()
        key = norm(line)
        if key == "injuries":
            in_injuries = True
            current_unit = None
            i += 1
            continue
        if not in_injuries:
            if key == "power play 1":
                current_unit = "PP:PP1"
                i += 1
                continue
            if key == "power play 2":
                current_unit = "PP:PP2"
                i += 1
                continue
        if line.upper() in POSITIONS and i + 1 < len(section):
            raw_name = section[i + 1].strip()
            player_name, status = _split_injury_status(raw_name)
            consumed = 2
            if not status and i + 2 < len(section) and section[i + 2].strip().upper() in INJURY_STATUSES:
                status = section[i + 2].strip().upper()
                consumed = 3
            if player_name and in_injuries:
                injuries[norm(player_name)] = status or "UNSPECIFIED"
            elif player_name and current_unit:
                power_play.append({"name": player_name, "unit": current_unit})
                if status:
                    injuries[norm(player_name)] = status
            i += consumed
            continue
        if in_injuries:
            player_name, status = _split_injury_status(line)
            if player_name and status:
                injuries[norm(player_name)] = status
        i += 1

    return {
        "team": team,
        "goalie_name": goalie_name,
        "goalie_status": norm(section[status_index]).upper(),
        "power_play": power_play,
        "injuries": injuries,
    }


def _resolve_roster_player(name, entries):
    target = norm(name)
    exact = [p for p in entries if norm(native_name(p)) == target]
    if len(exact) == 1:
        return exact[0]
    if len(exact) > 1:
        return None
    tokens = target.split()
    if len(tokens) < 2:
        return None
    last_name = tokens[-1]
    first_initial = tokens[0][0]
    candidates = []
    for player in entries:
        parts = norm(native_name(player)).split()
        if len(parts) >= 2 and parts[-1] == last_name and parts[0].startswith(first_initial):
            candidates.append(player)
    return candidates[0] if len(candidates) == 1 else None


def _game_lines(lines, game):
    away, home = game["away_team"], game["home_team"]
    starts = [
        i for i in range(len(lines) - 1)
        if (lines[i], lines[i + 1]) in {(away, home), (home, away)}
    ]
    if len(starts) != 1:
        raise ValueError(f"RotoWire matchup block missing or duplicated for {away}-{home}")
    start = starts[0]
    next_games = [
        i for i in range(start + 2, len(lines) - 1)
        if lines[i] in SLUGS and lines[i + 1] in SLUGS and lines[i] != lines[i + 1]
    ]
    end = min(next_games) if next_games else len(lines)
    return lines[start + 2:end]


def projected_games(capture, fetch_html=official_recap, fetch_roster=official_json, observed_at=utc_now):
    """Build projected NHL player pools from RotoWire; NHL feeds supply identity only."""
    slate_day = capture["date"]
    now = datetime.fromisoformat(observed_at().replace("Z", "+00:00"))
    issues = []
    games = []
    roster = []
    try:
        html = fetch_html(ROTOWIRE)
        lines = _rotowire_blocks(html, slate_day)
        observed = observed_at()
    except Exception as exc:
        return [], [], [{"source": ROTOWIRE, "reason": str(exc)}]

    for game in capture["official_schedule"]:
        gid = str(game["game_id"])
        start = datetime.fromisoformat(game["start_utc"].replace("Z", "+00:00"))
        if start <= now or game.get("game_state") not in {"FUT", "PRE"}:
            continue
        away, home = game["away_team"], game["home_team"]
        if away not in SLUGS or home not in SLUGS:
            issues.append({"game_id": gid, "reason": "team identity missing from RotoWire map"})
            continue
        try:
            block = _game_lines(lines, game)
            headers = {team: _team_header_index(block, team) for team in (away, home)}
            if any(index is None for index in headers.values()) or headers[away] == headers[home]:
                raise ValueError(f"RotoWire team heading missing for {away}-{home}")
            # RotoWire prints BOTH team headings first, then each team's
            # goalie/status/PP/injury block in the same displayed team order.
            ordered_teams = [team for _, team in sorted((headers[t], t) for t in (away, home))]
            detail_start = max(headers.values()) + 1
            goalie_status_positions = [
                i for i in range(detail_start, len(block))
                if norm(block[i]) in {"confirmed", "expected", "unknown"}
            ]
            if len(goalie_status_positions) < 2:
                raise ValueError(f"RotoWire did not publish both goalie status blocks for {away}-{home}")
            second_goalie_start = goalie_status_positions[1] - 1
            if second_goalie_start <= detail_start:
                raise ValueError(f"RotoWire goalie blocks are incomplete for {away}-{home}")
            sections = {
                ordered_teams[0]: block[detail_start:second_goalie_start],
                ordered_teams[1]: block[second_goalie_start:],
            }
            team_data = {
                team: _parse_rotowire_team(sections[team], team)
                for team in (away, home)
            }
            roster_data = {}
            roster_urls = {}
            for team in (away, home):
                url = f"{NHL}/roster/{team}/current"
                payload = fetch_roster(url)
                data = payload.get("data", payload) if isinstance(payload, dict) else None
                if not isinstance(data, dict):
                    raise ValueError(f"official identity roster missing for {team}")
                roster_data[team] = data
                roster_urls[team] = url

            goalie_ids = {}
            for team in (away, home):
                goalie_entries = roster_data[team].get("goalies", [])
                goalie = _resolve_roster_player(team_data[team]["goalie_name"], goalie_entries)
                if not goalie:
                    raise ValueError(
                        f"RotoWire goalie {team_data[team]['goalie_name']!r} did not resolve to one official {team} goalie"
                    )
                goalie_ids[team] = str(goalie["id"])

            team_skater_rows = {}
            for team, other in ((away, home), (home, away)):
                entries = [p for kind in ("forwards", "defensemen", "goalies")
                           for p in roster_data[team].get(kind, [])]
                injuries_by_id = {}
                for injury_name, status in team_data[team]["injuries"].items():
                    player = _resolve_roster_player(injury_name, entries)
                    if player:
                        injuries_by_id[str(player["id"])] = status
                    else:
                        issues.append({
                            "game_id": gid, "team": team,
                            "player": injury_name,
                            "reason": "RotoWire injury name did not resolve uniquely to official roster",
                        })

                units_by_id = {}
                for assignment in team_data[team]["power_play"]:
                    player = _resolve_roster_player(assignment["name"], entries)
                    if not player:
                        issues.append({
                            "game_id": gid, "team": team,
                            "player": assignment["name"],
                            "reason": "RotoWire power-play player did not resolve uniquely to official roster",
                        })
                        continue
                    player_id = str(player["id"])
                    units_by_id.setdefault(player_id, [])
                    units_by_id[player_id].append(assignment["unit"])

                rows = []
                for kind in ("forwards", "defensemen"):
                    for player in roster_data[team].get(kind, []):
                        player_id = str(player.get("id") or "")
                        if not player_id:
                            continue
                        injury_status = injuries_by_id.get(player_id)
                        if injury_status in ROSTER_UNAVAILABLE:
                            continue
                        units = sorted(set(units_by_id.get(player_id, [])))
                        rows.append({
                            "game_id": gid,
                            "team": team,
                            "player_id": player_id,
                            "player": native_name(player),
                            "goalie": goalie_ids[other],
                            "shoots": player.get("shootsCatches"),
                            "mode": "projected",
                            "confirmed": False,
                            "source": ROTOWIRE,
                            "published_at": observed,
                            "identity_source": roster_urls[team],
                            "identity_published_at": observed,
                            "projected_units": units,
                            "projected_unit": units[0] if units else None,
                            "unit_source": ROTOWIRE if units else None,
                            "unit_published_at": observed if units else None,
                            "availability": "QUESTIONABLE" if injury_status == "DTD" else "UNVERIFIED",
                            "availability_source": ROTOWIRE if injury_status else None,
                            "availability_published_at": observed if injury_status else None,
                        })
                if not rows:
                    raise ValueError(f"RotoWire/official roster join produced no eligible skaters for {team}")
                team_skater_rows[team] = rows

            row = {
                "game_id": gid,
                "date": slate_day,
                "away_team": away,
                "home_team": home,
                "start_utc": game["start_utc"],
                "away_goalie": goalie_ids[away],
                "home_goalie": goalie_ids[home],
                "away_skater_ids": [p["player_id"] for p in team_skater_rows[away]],
                "home_skater_ids": [p["player_id"] for p in team_skater_rows[home]],
                "away_goalie_status": team_data[away]["goalie_status"],
                "home_goalie_status": team_data[home]["goalie_status"],
                "mode": "projected",
                "confirmed": False,
                "source": ROTOWIRE,
                "published_at": observed,
                "lineup_source": ROTOWIRE,
            }
            games.append(row)
            roster.extend(team_skater_rows[away])
            roster.extend(team_skater_rows[home])
        except Exception as exc:
            issues.append({"game_id": gid, "source": ROTOWIRE, "reason": str(exc)})
    return games, roster, issues
