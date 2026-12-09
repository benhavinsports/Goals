"""Conservative, event-keyed NHL recap evidence. No rink-origin→net inference."""
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from html.parser import HTMLParser
from urllib.request import Request

try:
    from .nhl_official_inputs import open_public
except ImportError:
    from nhl_official_inputs import open_public

SLUGS = dict(zip(
    "ANA BOS BUF CAR CBJ CGY CHI COL DAL DET EDM FLA LAK MIN MTL NJD NSH NYI NYR OTT PHI PIT SEA SJS STL TBL TOR UTA VAN VGK WPG WSH".split(),
    "anaheim-ducks boston-bruins buffalo-sabres carolina-hurricanes columbus-blue-jackets calgary-flames chicago-blackhawks colorado-avalanche dallas-stars detroit-red-wings edmonton-oilers florida-panthers los-angeles-kings minnesota-wild montreal-canadiens new-jersey-devils nashville-predators new-york-islanders new-york-rangers ottawa-senators philadelphia-flyers pittsburgh-penguins seattle-kraken san-jose-sharks st-louis-blues tampa-bay-lightning toronto-maple-leafs utah-mammoth vancouver-canucks vegas-golden-knights winnipeg-jets washington-capitals".split(),
))
TARGETS = [
    ("five_hole", r"\bfive[- ]hole\b"),
    ("blocker_side", r"\b(?:blocker[- ]side|(?:over|past|under) (?:the |his |[a-z'-]+(?:'s)? )?blocker)\b"),
    ("glove_side", r"\b(?:glove[- ]side|(?:over|past|under) (?:the |his |[a-z'-]+(?:'s)? )?glove)\b"),
    ("far_side", r"\b(?:to the far side|beat [a-z'-]+ far side)\b"),
    ("short_side", r"\b(?:scored short side|beat [a-z'-]+ short side)\b"),
    ("over_shoulder", r"\bover (?:the |his |[a-z'-]+(?:'s)? )?shoulder\b"),
]
ACTIONS = [
    ("put_back", r"\b(?:scor(?:e|ed|ing)|buri(?:ed|es)|bur(?:y|ying)|driv(?:e|es|ing)|pounc(?:ed|es)|knock(?:ed|s)|convert(?:ed|s)|put(?:s)?|backhand(?:ed|s)?)\b[^.]{0,50}\brebound\b"),
    ("deflection", r"\b(?:tip(?:ped|ping)|deflect(?:ed|ing)|redirect(?:ed|ing))\b"),
    ("one_timer", r"\bone[- ]tim(?:er|ed|ing|es)\b"),
    ("backhand", r"\bbackhand(?:ed)?\b"),
    ("wrist", r"\bwrist shot\b"),
    ("slap", r"\bslap shot\b"),
    ("snap", r"\bsnap shot\b"),
]
ORIGINS = [
    ("stretch_pass", r"\bstretch pass\b"),
    ("rebound", r"\brebound\b"),
    ("turnover", r"\b(?:turnover|intercepted|failed clear)\b"),
    ("faceoff_win", r"\bface[- ]off win\b"),
    ("give_and_go", r"\bgive[- ]and[- ]go\b"),
    ("rush", r"\b(?:odd[- ]man rush|(?:off|on) (?:the|a) rush|2[- ]on[- ]1|3[- ]on[- ]2)\b"),
]
BREAKDOWNS = [
    ("intercepted_pass", r"\bintercepted [a-z'.-]+(?: [a-z'.-]+){0,3}'s pass\b[^.!?]{0,45}\band (?:found|fed|sent|scored|beat)\b"),
    ("screen", r"\b(?:through a screen|past a [a-z' -]+ screen)\b"),
    ("missed_clear", r"\b(?:failed to clear|fanned on (?:his|the) clear)\b"),
    ("behind_coverage", r"\b(?:got|getting) behind\b"),
    ("beaten_to_net", r"\b(?:beat|beating) (?:(?:one|two|three|[1-3]) )?defenders? to the net\b"),
    ("unpressured", r"\bfailed to pressure\b"),
]
# Only a documented release location is a lane observation. A pass out of a
# lane, an earlier rebound shot, or a coordinate by itself does not label it.
LANES = [
    ("high_slot", r"\b(?:from|in) (?:the )?(?:high slot|top of the slot|upper slot)\b"),
    ("low_slot", r"\b(?:from|in) (?:the )?(?:low slot|bottom of the slot)\b"),
    ("r_point", r"\bfrom (?:the )?right point\b"),
    ("l_point", r"\bfrom (?:the )?left point\b"),
    ("center_point", r"\bfrom (?:the )?(?:center|middle) (?:of the blue line|point)\b"),
    ("r_circle", r"\bfrom (?:the )?(?:(?:top|bottom|edge) of (?:the )?)?right (?:face[- ]off )?circle\b"),
    ("l_circle", r"\bfrom (?:the )?(?:(?:top|bottom|edge) of (?:the )?)?left (?:face[- ]off )?circle\b"),
    ("crease", r"\b(?:from|in|at) (?:the )?(?:crease|top of the crease|blue paint)\b"),
    ("r_net_side", r"\b(?:from|at) (?:the )?right (?:side of the net|post)\b"),
    ("l_net_side", r"\b(?:from|at) (?:the )?left (?:side of the net|post)\b"),
]
FINISH_START = re.compile(
    r"\b(?:one[- ]timed|snapped|wristed|lifted|fired|rifled|wired|ripped|"
    r"shot|blasted|backhanded|beat|scored|grabbed a rebound and|"
    r"(?:wrist|snap|slap|backhand) shot|one[- ]timer|tip[- ]in)\b")


def reviewed_style(paragraph, action, goal):
    """Recognize documented behaviors, never an archetype from a release label."""
    p = paragraph
    pos = str(goal.get("shooterPosition") or "").upper()
    if re.search(r"\b(?:rebounded|got to|pounced on|buried|knocked in|put (?:in|home)|collected)\b.{0,35}\brebound\b", p):
        return "rebound_finisher"
    if action == "deflection" and pos in {"C", "L", "R", "LW", "RW", "F"} and re.search(r"\b(?:in front|crease|net[- ]front)\b", p):
        return "net_front_redirector"
    # Don't give the scorer movement attributed to a named passer in a
    # subordinate setup clause. Conservative missing labels are reviewable.
    scorer_action = re.split(r"\b(?:after|following|off a pass from|off a feed from)\b", p, maxsplit=1)[0]
    carrying = re.search(r"\b(?:carried|skated|drove|cut|stepped|walked|moved|pinched)\b.{0,45}\b(?:into|to|through|between|inside|down from)\b", scorer_action)
    if carrying:
        return "mobile_defenseman_stepping_inside" if pos == "D" else "puck_carrying_middle_lane_finisher"
    if action == "one_timer" and pos == "D" and re.search(r"\b(?:off a pass|off a feed|return pass|one[- ]tim(?:ed|er) a pass)\b", p):
        return "defenseman_one_timing_return_feed"
    if re.search(r"\b(?:catch[- ]and[- ]release|scored on the rush with|one[- ]tim(?:ed|er)\b.{0,32}\bon the rush)\b", p):
        return "rush_catch_and_release_finisher"
    if re.search(r"\b(?:off a pass|off a feed|following a pass|after taking a pass|one[- ]timed a pass)\b", p) and re.search(r"\b(?:slot|between the dots)\b",p):
        return "interior_receiver"
    return None


PERIODS = {1:r"(?:of|in) the first(?: period)?\b",
           2:r"(?:of|in) the second(?: period)?\b",
           3:r"(?:of|in) the third(?: period)?\b",
           4:r"(?:of|in) overtime\b"}


class Body(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.paragraphs = []
        self.depth = 0
        self.active = None
    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == 'div':
            if self.depth:
                self.depth += 1
            elif "oc-c-markdown-stories" in attrs.get("class", "").split():
                self.depth = 1
        if self.depth and tag == 'p':
            self.active = []
    def handle_endtag(self, tag):
        if tag == 'p' and self.active is not None:
            self.paragraphs.append(" ".join("".join(self.active).split()))
            self.active = None
        if tag == 'div' and self.depth:
            self.depth -= 1
    def handle_data(self, fragment):
        if self.active is not None:
            self.active.append(fragment)


def recap_url(game):
    away = SLUGS.get(game["away_team"])
    home = SLUGS.get(game["home_team"])
    if not (away and home):
        return None
    d = date.fromisoformat(game["date"])
    stamp = f"{d.strftime('%B').lower()}-{d.day}-{d.year}"
    return f"https://www.nhl.com/news/{away}-{home}-game-recap-{stamp}"


def normalize(s):
    return s.replace("’", "'").replace("–", "-").lower()


def extract(html, goals, source, observed_at):
    doc = Body()
    doc.feed(html)
    paragraphs = [normalize(s) for s in doc.paragraphs]
    output = []
    for goal in goals:
        if goal.get("emptyNet") is not False or not goal.get("goalieId"):
            continue
        name = normalize(goal.get("scorer_last_name") or "")
        period = PERIODS.get(goal.get("period"))
        time = (goal.get("time_in_period") or "").lstrip("0")
        if not name or not time or not period:
            continue
        # Must be a unique official event: credited scorer, elapsed clock,
        # and period together, within the same individual goal paragraph.
        same_clock = sum(g.get("shooterId") == goal.get("shooterId")
                         and (g.get("time_in_period") or "").lstrip("0") == time for g in goals)
        clock = r"\bat (?:0)?"+re.escape(time)+r"\b"
        def hits_event(p):
            if (not re.match(r"^(?:[a-z'.-]+ )?"+re.escape(name)+r"\b",p)
                    or not re.search(clock,p)
                    or re.search(r"\b(?:disallowed|waved off|no goal)\b",p)):
                return False
            if re.search(clock+r"\s+"+period,p):
                return True
            if any(re.search(clock+r"\s+"+other,p) for other in PERIODS.values()):
                return False
            # Some paragraphs omit 'of the first'. Only allow this where the
            # credited scorer/clock keys are already unique within the game.
            return same_clock == 1
        found = [p for p in paragraphs if hits_event(p)]
        if len(found) != 1:
            continue
        p = found[0]
        # Multiple different entry descriptions may conflict; do not resolve
        # their meaning from position or by assigning a first match.
        targets = [tag for tag, pattern in TARGETS if re.search(pattern,p)]
        # Blocker/glove observations are more specific than relative far/short side.
        specific = [tag for tag in targets if tag not in {"far_side", "short_side"}]
        # A relative far/short side alone is NOT a repeatable goalie-body
        # concession because it depends on where the scorer shot from.
        targets = specific
        out = {"gameId":goal["gameId"], "eventId":goal["eventId"], "date":goal["date"],
               "shooterId":goal["shooterId"], "goalieId":goal["goalieId"], "source":source,
               "published_at":observed_at, "annotation_method":"NHL recap matched to credited scorer and goal clock"}
        if len(targets) == 1:
            out["goalieTarget"] = targets[0]
        for key, patterns in (("finishingAction", ACTIONS), ("opportunityOrigin", ORIGINS),
                              ("defensiveBreakdown", BREAKDOWNS)):
            hits = [tag for tag, pattern in patterns if re.search(pattern,p)]
            if key == "finishingAction" and "put_back" in hits:
                hits = ["put_back"]
            if len(hits) == 1:
                out[key] = hits[0]
        # Shot type is accepted only for an actual credited goal joined to
        # the separate recap net-entry description, and never as a route by itself.
        official_action = {"wrist":"wrist", "snap":"snap", "slap":"slap", "backhand":"backhand",
                           "tip-in":"deflection", "deflected":"deflection"}.get(goal.get("officialShotType"))
        if "goalieTarget" in out and not out.get("finishingAction") and official_action:
            out["finishingAction"] = official_action
        release_clauses = [piece for piece in re.split(r"[.;]|\band (?:then|was)\b", p)
                           if FINISH_START.search(piece)]
        lane_hits = {tag for tag, pattern in LANES for piece in release_clauses
                     if re.search(pattern, piece)}
        if len(lane_hits) == 1:
            out["shotOriginZone"] = lane_hits.pop()
            # Preserve, rather than resolve, a stark origin contradiction:
            # a nominal high-slot description with coordinates by the crease.
            xy = goal.get("shot_origin_xy") or []
            if (out["shotOriginZone"] == "high_slot" and len(xy) == 2
                    and all(isinstance(v, (int, float)) for v in xy)
                    and abs(xy[0]) >= 80 and abs(xy[1]) <= 10):
                out["zoneBoundary"] = True
        if re.search(r"\b(?:wide[- ]open net|open net after|goalie (?:was )?down|collided with (?:the goalie|[a-z'-]+))\b", p):
            out["conditionalGoalieState"] = "documented_nonstandard_goalie_position"
        label = reviewed_style(p, out.get("finishingAction"), goal)
        if label:
            out["shooterArchetype"] = label
        # G6/G7 observations don't depend on a G4 goal-mouth description.
        # Retain the explicitly observed event context without guessing a zone
        # or treating an action by itself as a goalie concession route.
        if (("goalieTarget" in out and "finishingAction" in out)
                or "opportunityOrigin" in out or "defensiveBreakdown" in out
                or "shotOriginZone" in out or "shooterArchetype" in out):
            output.append(out)
    return output


def official_recap(url):
    q = Request(url, headers={"User-Agent":"Blender/1.0", "Accept":"text/html"})
    with open_public(q, timeout=12) as r:
        if r.geturl().split("?")[0].rstrip("/") != url:
            raise ValueError("recap redirected away from the dated matchup")
        return r.read(2_500_000).decode("utf-8", "replace")


def collect_annotations(games, goals, fetch=official_recap, workers=5):
    from datetime import datetime, timezone
    by_game = {}
    for g in goals:
        by_game.setdefault(g["gameId"], []).append(g)
    relevant = [g for g in games if g["game_id"] in by_game]
    def one(game):
        url = recap_url(game)
        if not url:
            return [], {"game_id":game["game_id"],"reason":"no recap URL"}
        try:
            html = fetch(url)
        except (OSError, ValueError) as e:
            return [], {"game_id":game["game_id"],"source":url,"reason":str(e)}
        at = datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00","Z")
        return extract(html,by_game[game["game_id"]],url,at), None
    annotations, errors = [], []
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for rows, error in pool.map(one,relevant):
            annotations.extend(rows)
            if error:
                errors.append(error)
    return annotations, errors

