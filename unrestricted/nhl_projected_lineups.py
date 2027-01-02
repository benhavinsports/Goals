"""RotoWire projected lineup intake joined to official NHL player identities."""
from datetime import date, datetime
from html.parser import HTMLParser
from urllib.request import Request
import re
import unicodedata
import hashlib

try:
    from .nhl_official_inputs import NHL, official_json, utc_now, open_public
    from .nhl_recap_evidence import SLUGS
except ImportError:
    from nhl_official_inputs import NHL, official_json, utc_now, open_public
    from nhl_recap_evidence import SLUGS

ROTOWIRE = "https://www.rotowire.com/hockey/nhl-lineups.php"
ROTOWIRE_ADV = "https://www.rotowire.com/daily/nhl/nhl_adv_lineups.php"
ROTOWIRE_TOMORROW = ROTOWIRE + "?date=tomorrow"


def norm(value):
    value = value.replace("’","'").replace("‘","'").replace("ʼ","'")
    value = unicodedata.normalize("NFKD", value).encode("ascii", errors="ignore").decode()
    return re.sub(r"[^a-z0-9]+", " ", value.lower()).strip()


def native_name(p):
    return p["firstName"]["default"] + " " + p["lastName"]["default"]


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


def fetch_rotowire(url):
    """Fetch the provider page live; do not reuse the seven-day NHL-recap cache."""
    request = Request(url, headers={
        "User-Agent": "Mozilla/5.0 (compatible; NHL-True-Blender/1.0)",
        "Accept": "text/html",
    })
    with open_public(request, timeout=20) as response:
        final = response.geturl()
        if final.split("?")[0].rstrip("/") != url.split("?")[0].rstrip("/"):
            raise ValueError("RotoWire redirected away from the lineup endpoint")
        raw = response.read(12_000_001)
        if len(raw) > 12_000_000:
            raise ValueError("RotoWire response too large to parse completely")
        return raw.decode("utf-8", "replace")


ROSTER_UNAVAILABLE = {"OUT", "IR", "IR-LT", "IR-NR"}
INJURY_STATUSES = {"DTD", "DAY", "OUT", "IR", "IR-LT", "IR-NR"}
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


class _RotoWireAdvanced(HTMLParser):
    TEXT_BLOCKS = {"a", "br", "div", "li", "p", "section", "article",
                   "h1", "h2", "h3", "h4", "span"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.events = []
        self.parts = []
        self.table = None
        self.row = None
        self.cell = None
        self.skip = 0

    def flush_text(self):
        value = re.sub(r"\s+", " ", " ".join(self.parts)).strip()
        if value:
            self.events.append(("text", value))
        self.parts = []

    def handle_starttag(self, tag, attrs):
        if tag in {"script", "style", "noscript"}:
            self.skip += 1
        if tag in self.TEXT_BLOCKS:
            self.flush_text()
        if tag == "table":
            self.flush_text()
            self.table = []
        elif tag == "tr" and self.table is not None:
            self.flush_text()
            self.row = []
        elif tag in {"td", "th"} and self.row is not None:
            self.flush_text()
            self.cell = []

    def handle_data(self, data):
        if self.skip:
            return
        self.parts.append(data)
        if self.cell is not None:
            self.cell.append(data)

    def handle_endtag(self, tag):
        if tag in {"td", "th"} and self.cell is not None:
            self.flush_text()
            self.row.append(re.sub(r"\s+", " ", " ".join(self.cell)).strip())
            self.cell = None
        elif tag == "tr" and self.row is not None and self.table is not None:
            self.flush_text()
            if self.row:
                self.table.append(self.row)
            self.row = None
        elif tag == "table" and self.table is not None:
            self.flush_text()
            self.events.append(("table", self.table))
            self.table = None
        if tag in self.TEXT_BLOCKS:
            self.flush_text()
        if tag in {"script", "style", "noscript"} and self.skip:
            self.skip -= 1


def _rotowire_advanced_units(html, slate_day):
    """Read only explicit RotoWire even-strength line labels and player rows."""
    parser = _RotoWireAdvanced()
    parser.feed(html)
    parser.flush_text()
    day = date.fromisoformat(slate_day)
    month = day.strftime("%b").lower()
    date_pattern = re.compile(rf"\b{re.escape(month)}\s+0?{day.day}\s+{day.year}\b", re.I)
    if not any(kind == "text" and date_pattern.search(norm(value))
               for kind, value in parser.events):
        raise ValueError(f"RotoWire advanced-lineup page is not dated {slate_day}")

    assignments = {team: [] for team in SLUGS}
    injuries = {team: {} for team in SLUGS}
    pending_line = None
    for kind, value in parser.events:
        if kind == "text":
            key = norm(value)
            match = re.fullmatch(r"line ([1-4])", key)
            if match:
                pending_line = int(match.group(1))
            elif key in {"goalies", "goalie", "power play lines", "line statistics"}:
                pending_line = None
            continue
        if kind != "table" or pending_line is None:
            continue

        rows = value or []
        header_index = next((
            i for i, row in enumerate(rows)
            if {"name", "team", "pos"}.issubset({norm(cell) for cell in row})
        ), None)
        if header_index is None:
            pending_line = None
            continue
        # A table can repeat its player columns side by side. Read each
        # Name/Team/Pos group separately, without borrowing another group's team.
        headers = [norm(cell) for cell in rows[header_index]]
        indices = [[i for i, col in enumerate(headers) if col == field]
                   for field in ("name", "team", "pos")]
        for name_index, team_index, pos_index in zip(*indices):
            for row in rows[header_index + 1:]:
                if max(name_index, team_index, pos_index) >= len(row):
                    continue
                raw_name = row[name_index].strip()
                team = row[team_index].strip().upper()
                pos = row[pos_index].strip().upper()
                if team not in SLUGS or not raw_name or pos not in POSITIONS | {"W", "F", "D"}:
                    continue
                player_name, status = _split_injury_status(raw_name)
                if not player_name:
                    continue
                if status:
                    injuries[team][norm(player_name)] = status
                group = "D" if pos in {"D", "LD", "RD"} else "F"
                assignment = {"name": player_name, "unit": f"EV:{group}{pending_line}"}
                if assignment not in assignments[team]:
                    assignments[team].append(assignment)
        pending_line = None
    return assignments, injuries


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
    match = re.match(r"^(.*?)\s+(DTD|DAY|OUT|IR(?:-LT|-NR)?)$", value, re.I)
    if match:
        status = match.group(2).upper()
        return match.group(1).strip(), ("DTD" if status == "DAY" else status)
    if value.upper() in INJURY_STATUSES:
        status = "DTD" if value.upper() == "DAY" else value.upper()
        return "", status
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
    raw = str(name or "").strip()
    target = norm(raw)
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
    if len(candidates) == 1:
        return candidates[0]
    # RotoWire advanced-line tables sometimes visibly truncate a long surname
    # with an ellipsis (e.g. "Alex Lafe..."). Only use prefix matching when
    # that truncation marker is explicit, and require one unique official ID.
    if raw.endswith(("...", "…")):
        prefix_matches = []
        for player in entries:
            parts = norm(native_name(player)).split()
            if (len(parts) >= 2 and parts[0].startswith(tokens[0])
                    and parts[-1].startswith(last_name)):
                prefix_matches.append(player)
        if len(prefix_matches) == 1:
            return prefix_matches[0]
    return None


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


def projected_games(capture, fetch_html=fetch_rotowire, fetch_roster=official_json, observed_at=utc_now, *, whole_slate=False, fetch_supplement=None, fetch_dressed=None):
    """Build projected NHL player pools from RotoWire; NHL feeds supply identity only."""
    slate_day = capture["date"]
    now = datetime.fromisoformat(observed_at().replace("Z", "+00:00"))
    issues = []
    games = []
    roster = []
    primary_url = ROTOWIRE
    try:
        html = fetch_html(primary_url)
        lines = _rotowire_blocks(html, slate_day)
        observed = observed_at()
    except Exception as exc:
        # The site's day rollover can lag Eastern midnight. Read only the
        # RotoWire alternate day page when its own heading matches the slate.
        if fetch_supplement is None or str(exc)!=f"RotoWire lineup page is not dated {slate_day}":
            return [], [], [{"source": primary_url, "reason": str(exc)}]
        try:
            primary_url = ROTOWIRE_TOMORROW
            html = fetch_html(primary_url)
            lines = _rotowire_blocks(html, slate_day)
            observed = observed_at()
        except Exception as second:
            return [], [], [{"source": ROTOWIRE, "reason": str(exc)}, {"source": primary_url, "reason": str(second)}]

    advanced_assignments = {team: [] for team in SLUGS}
    advanced_injuries = {team: {} for team in SLUGS}
    advanced_observed = None
    try:
        advanced_html = fetch_html(ROTOWIRE_ADV)
        advanced_assignments, advanced_injuries = _rotowire_advanced_units(
            advanced_html, slate_day
        )
        advanced_observed = observed_at()
    except Exception as exc:
        # Advanced line units supplement the dated starting-lineups page.
        # Their absence never removes a skater from the eligible population.
        issues.append({"source": ROTOWIRE_ADV, "reason": str(exc)})


    for game in capture["official_schedule"]:
        gid = str(game["game_id"])
        start = datetime.fromisoformat(game["start_utc"].replace("Z", "+00:00"))
        if not whole_slate and (start <= now or game.get("game_state") not in {"FUT", "PRE"}):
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

            dressed_receipt = None
            if fetch_dressed is not None and 0 < (start - datetime.fromisoformat(observed_at().replace("Z", "+00:00"))).total_seconds() <= 3600:
                from .official_playing_roster import parse_playing_roster, roster_url
                try:
                    # A full official game roster supersedes stale projected availability,
                    # but does not invent even-strength / power-play assignments.
                    raw = fetch_dressed(roster_url(game))
                    dressed_receipt = parse_playing_roster(raw, game, roster_data, observed_at())
                except Exception as exc:
                    dressed_receipt = None
                    issues.append({"game_id":gid,"source":"official NHL playing roster","reason":str(exc)})
                if dressed_receipt and any(goalie_ids[t] not in dressed_receipt["teams"][t]["dressed_goalie_ids"] for t in (away, home)):
                    raise ValueError("Projected starter not dressed on verified official game roster; refresh goalie source")
            team_skater_rows = {}
            for team, other in ((away, home), (home, away)):
                entries = [p for kind in ("forwards", "defensemen", "goalies")
                           for p in roster_data[team].get(kind, [])]
                injuries_by_id = {}
                injury_sources_by_id = {}
                all_injuries = (
                    list(team_data[team]["injuries"].items())
                    + list(advanced_injuries.get(team, {}).items())
                )
                for injury_name, status in all_injuries:
                    player = _resolve_roster_player(injury_name, entries)
                    if player:
                        player_id = str(player["id"])
                        prior = injuries_by_id.get(player_id)
                        if status in ROSTER_UNAVAILABLE or prior not in ROSTER_UNAVAILABLE:
                            injuries_by_id[player_id] = status
                        injury_sources_by_id.setdefault(player_id, []).append(
                            ROTOWIRE_ADV if injury_name in advanced_injuries.get(team, {}) else primary_url
                        )
                    else:
                        issues.append({
                            "game_id": gid, "team": team,
                            "player": injury_name,
                            "reason": "RotoWire injury name did not resolve uniquely to official roster",
                        })

                units_by_id = {}
                unit_sources_by_id = {}
                unit_times_by_id = {}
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
                    unit = assignment["unit"]
                    units_by_id.setdefault(player_id, [])
                    units_by_id[player_id].append(unit)
                    unit_sources_by_id.setdefault(player_id, {})[unit] = primary_url
                    unit_times_by_id.setdefault(player_id, {})[unit] = observed

                for assignment in advanced_assignments.get(team, []):
                    player = _resolve_roster_player(assignment["name"], entries)
                    if not player:
                        issues.append({
                            "game_id": gid, "team": team,
                            "player": assignment["name"],
                            "reason": "RotoWire advanced-line player did not resolve uniquely to official roster",
                        })
                        continue
                    player_id = str(player["id"])
                    unit = assignment["unit"]
                    units_by_id.setdefault(player_id, [])
                    units_by_id[player_id].append(unit)
                    unit_sources_by_id.setdefault(player_id, {})[unit] = ROTOWIRE_ADV
                    if advanced_observed:
                        unit_times_by_id.setdefault(player_id, {})[unit] = advanced_observed

                rows = []
                for kind in ("forwards", "defensemen"):
                    for player in roster_data[team].get(kind, []):
                        player_id = str(player.get("id") or "")
                        if not player_id:
                            continue
                        injury_status = injuries_by_id.get(player_id)
                        if dressed_receipt:
                            if player_id not in dressed_receipt["teams"][team]["dressed_skater_ids"]:
                                continue
                        elif injury_status in ROSTER_UNAVAILABLE:
                            continue
                        units = sorted(set(units_by_id.get(player_id, [])))
                        unit_sources = unit_sources_by_id.get(player_id, {})
                        unit_times = unit_times_by_id.get(player_id, {})
                        rows.append({
                            "game_id": gid,
                            "team": team,
                            "player_id": player_id,
                            "player": native_name(player),
                            "goalie": goalie_ids[other],
                            "shoots": player.get("shootsCatches"),
                            "mode": "projected",
                            "confirmed": False,
                            "source": primary_url,
                            "published_at": observed,
                            "identity_source": roster_urls[team],
                            "identity_published_at": observed,
                            "projected_units": units,
                            "projected_unit": units[0] if units else None,
                            "unit_source": unit_sources.get(units[0]) if units else None,
                            "unit_published_at": unit_times.get(units[0]) if units else None,
                            "unit_source_by_unit": unit_sources,
                            "unit_published_at_by_unit": unit_times,
                            "availability": "DRESSED" if dressed_receipt else "QUESTIONABLE" if injury_status == "DTD" else "UNVERIFIED",
                            "availability_source": dressed_receipt["source"] if dressed_receipt else
                                (injury_sources_by_id.get(player_id) or [primary_url])[0] if injury_status else None,
                            "availability_published_at": dressed_receipt["observed_at"] if dressed_receipt else observed if injury_status else None,
                        })
                if not rows:
                    raise ValueError(f"RotoWire/official roster join produced no eligible skaters for {team}")
                team_skater_rows[team] = rows

            secondary_receipts = []
            if fetch_supplement is not None and any(
                    len({p["player_id"] for p in rs if u in p["projected_units"]}) != n
                    for rs in team_skater_rows.values()
                    for u,n in {**{f"EV:F{i}":3 for i in range(1,5)},**{f"EV:D{i}":2 for i in range(1,4)}}.items()):
                try:
                    from .secondary_lineups import secondary_url, parse_secondary, fill_missing_units
                except ImportError:
                    from secondary_lineups import secondary_url, parse_secondary, fill_missing_units
                secondary_source = secondary_url(game)
                try:
                    supplied = parse_secondary(fetch_supplement(secondary_source), game, observed_at())
                    for team, rows in team_skater_rows.items():
                        additions, held = fill_missing_units(rows, supplied[team])
                        secondary_receipts.append({"team":team,**supplied[team],
                                                  "assignments": additions,"conflicts":held})
                        for h in held:
                            issues.append({"game_id":gid,"team":team,"source":secondary_source,**h})
                except Exception as exc:
                    issues.append({"game_id":gid,"source":secondary_source,"reason":str(exc)})

            for team, rows in team_skater_rows.items():
                for number in range(1, 5):
                    unit = f"EV:F{number}"
                    members = sorted({p["player_id"] for p in rows if unit in p["projected_units"]})
                    if len(members) != 3:
                        issues.append({"game_id": gid, "team": team, "unit": unit,
                                       "source": ROTOWIRE_ADV, "observed_player_ids": members,
                                       "reason": "Projected forward line does not contain three unique skaters"})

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
                "source": primary_url,
                "published_at": observed,
                "lineup_source": primary_url,
                "secondary_lineup_receipts": secondary_receipts,
                "goalie_confirmation_receipts": {
                    team: {"game_id": gid, "date": slate_day, "team": team,
                           "goalie_id": goalie_ids[team], "goalie_name": team_data[team]["goalie_name"],
                           "status": team_data[team]["goalie_status"], "source": primary_url,
                           "observed_at": observed, "source_sha256": hashlib.sha256(html.encode("utf-8")).hexdigest()}
                    for team in (away, home)
                },
                **({"official_playing_roster_receipt": dressed_receipt} if dressed_receipt else {}),
            }
            games.append(row)
            roster.extend(team_skater_rows[away])
            roster.extend(team_skater_rows[home])
        except Exception as exc:
            issues.append({"game_id": gid, "source": primary_url, "reason": str(exc)})
    return games, roster, issues
