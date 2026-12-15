"""Ledger-only evidence from the official goal video's own event description."""
import re
from urllib.parse import urlsplit

from unrestricted.nhl_recap_evidence import ACTIONS, normalize


def clip_id(url):
    parsed = urlsplit(url or "")
    if parsed.scheme != "https" or parsed.hostname not in {"nhl.com", "www.nhl.com"}:
        return None
    match = re.search(r"^/video/(?:[^/]+/)*[^/]+-(\d{10,})/?$", parsed.path)
    return match[1] if match else None


ARCHETYPES = {
    "net_front_redirector": (
        r"\b(?:tips|redirects|deflects)\b[^.;]{0,75}\b(?:at the doorstep|in front|out front|at the crease|net.front)\b",
        r"\b(?:in front|out front|at the doorstep|at the crease|net.front)\b[^.;]{0,80}\b(?:tips|redirects|deflects|tipping it in)\b",
    ),
    "rebound_finisher": (
        r"\b(?:buries|puts home|puts back|knocks home|pokes home|sweeps home|fires home|tucks home|jams home|backhands|jams in|swats home|pounces on)\b[^.;]{0,35}\b(?:the|a|his own) rebound\b",
    ),
    "point_shooter_through_traffic": (
        r"\bfrom the (?:blue line|(?:left |right )?point)\b[^.;]{0,45}\bthrough (?:a screen|traffic)\b",
        r"\bthrough (?:a screen|traffic)\b[^.;]{0,45}\bfrom the (?:blue line|(?:left |right )?point)\b",
    ),
    "interior_receiver": (
        r"\b(?:one.times|one.timing|redirects|taps home|buries)\b[^.;]{0,50}\b(?:feed|pass|dish)\b[^.;]{0,55}\b(?:in the (?:high |low )?slot|at the doorstep|out front)\b",
        r"\b(?:in the (?:high |low )?slot|at the doorstep|out front)\b[^.;]{0,55}\b(?:one.times|one.timing|redirects|taps home|buries)\b[^.;]{0,50}\b(?:feed|pass|dish)\b",
    ),
    "puck_carrying_middle_lane_finisher": (
        r"\b(?:skates|carries|cuts|drives|stickhandles)\b[^.;]{0,55}\b(?:into the (?:high |low )?slot|down the middle)\b[^.;]{0,75}\b(?:scores|beats|rips|fires|snaps|shoots|lifts)\b",
    ),
}
TARGETS = {
    "glove_side": r"\b(?:over|under|past|by|underneath) (?:the |his |[a-z' .-]{1,32}'s )?(?:glove|catching glove)\b|\b(?:high|low|beats? [a-z .'-]{2,42}) glove[- ]side\b",
    "blocker_side": r"\b(?:over|under|past|by|underneath) (?:the |his |[a-z' .-]{1,32}'s )?blocker\b|\b(?:high|low|beats? [a-z .'-]{2,42}) blocker[- ]side\b",
    "five_hole": r"\b(?:through|goes|slides|sneaks|slips|tucks)[^.;]{0,35}\bfive[- ]hole\b|\b(?:through|between) (?:the |his |[a-z' .-]{1,32}'s )?(?:legs|pads)\b",
    "over_shoulder": r"\bover (?:the |his |[a-z' .-]{1,32}'s )?(?:left |right )?shoulder\b",
}
ZONES = {
    "high_slot": r"\b(?:from|in) the high slot\b",
    "low_slot": r"\b(?:from|in) the low slot\b",
    "l_circle": r"\bfrom the left (?:face[- ]off )?circle\b",
    "r_circle": r"\bfrom the right (?:face[- ]off )?circle\b",
    "l_point": r"\bfrom the left point\b",
    "r_point": r"\bfrom the right point\b",
}


def annotation(goal, url, description):
    expected = clip_id(goal.get("clip"))
    if not expected or clip_id(url) != expected:
        return {}
    text = " ".join(normalize(description or "").split())
    scorer = " ".join(normalize(goal.get("shooterName") or "").split())
    if not scorer or not re.match(r"^" + re.escape(scorer) + r"\b", text):
        return {}
    # Finish clauses should not inherit a target from a save, prior shot,
    # waived goal, or shootout in the same promotional description.
    row = {}
    if not re.search(r"\b(?:no goal|waved off|disallowed|shootout)\b", text):
        styles = [k for k, patterns in ARCHETYPES.items() if any(re.search(p, text) for p in patterns)]
        # A missing goalie on an empty-net goal must not suppress shooter-side
        # evidence. Goalie target is the only field gated on a confirmed goalie.
        targets = ([k for k, p in TARGETS.items() if re.search(p, text)]
                   if goal.get("emptyNet") is False and goal.get("goalieId") else [])
        zones = [k for k, p in ZONES.items() if re.search(p, text)]
        actions = [k for k, p in ACTIONS if re.search(p, text)]
        if re.search(r"\b(?:tips|redirects|deflects)\b", text):
            actions.append("deflection")
        if re.search(r"\b(?:wrister|wrist shot)\b", text):
            actions.append("wrist")
        if re.search(r"\bbackhands\b", text):
            actions.append("backhand")
        if "rebound_finisher" in styles:
            actions = ["put_back"]
        if len(styles) == 1:
            row.update(shooterArchetype=styles[0], shooterArchetypeSource=url)
        if len(zones) == 1 and not re.search(r"\b(?:pass|feed|dish) from the\b", text):
            row.update(edgeArea=zones[0], edgeAreaSource=url)
        if len(targets) == 1 and not re.search(r"\b(?:save|stopped|turned aside|rebound|poke.check)\b", text):
            row["goalieTarget"] = targets[0]
        if len(set(actions)) == 1:
            row["finishingAction"] = actions[0]
    if row:
        row.update({k:goal.get(k) for k in ("gameId", "eventId", "shooterId", "date")})
        row["goalieId"] = str(goal.get("goalieId") or "")
        row["emptyNet"] = goal.get("emptyNet")
        row.update(source=url, annotation_method="Official NHL clip linked to the credited goal event")
        if row.get("finishingAction"):
            row["ledgerFinishSource"] = url
        if row.get("goalieTarget"):
            row["ledgerTargetSource"] = url
    return row


def index(bundle):
    return {(str(row.get("gameId") or ""), str(row.get("eventId") or ""),
             str(row.get("shooterId") or ""), str(row.get("goalieId") or "")): row
            for row in bundle.get("annotations", [])}
