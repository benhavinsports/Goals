"""Build dated, read-only ledger evidence from official event-linked clip captions.

Run: python -m scripts.collect_ledger_goal_clips <player-ledger.json> <output.json>
No prose is stored or published. Output is a subset of credited goals, not a
complete map of net entry or skater archetypes.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from html.parser import HTMLParser
import json
from pathlib import Path
from urllib.request import Request

from unrestricted.nhl_official_inputs import open_public
from nhl_true_blender_engine.player_ledger_clips import annotation, clip_id


class Description(HTMLParser):
    value = None

    def handle_starttag(self, tag, attrs):
        if tag == "meta":
            attrs = dict(attrs)
            if attrs.get("name") == "description":
                self.value = attrs.get("content")


def fetch(goal):
    clip = goal.get("clip")
    if not clip_id(clip):
        return None
    url = clip.replace("https://nhl.com/", "https://www.nhl.com/", 1)
    try:
        req = Request(url, headers={"User-Agent": "Mozilla/5.0", "Accept": "text/html"})
        with open_public(req, timeout=12) as res:
            if clip_id(res.geturl()) != clip_id(url):
                return None
            text = res.read(85000).decode("utf-8", "replace")
        parser = Description()
        parser.feed(text)
    except (OSError, ValueError):
        return None
    if parser.value and len(parser.value) > 25:
        return url, parser.value
    return None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ledger", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--workers", type=int, default=12, choices=range(1, 33), metavar="1–32")
    args = parser.parse_args()
    ledger = json.loads(args.ledger.read_text())
    official = ledger["official_season_coverage"]
    goals = [r for player in ledger["skaters"].values() for r in player["official_goal_events"]]
    available = [r for r in goals if clip_id(r.get("clip"))]
    observations, reviewed = [], 0
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        for goal, caption in zip(available, pool.map(fetch, available)):
            if caption:
                reviewed += 1
                row = annotation(goal, *caption)
                if row:
                    observations.append(row)
    report = {
        "season": official["season"], "observed_at": datetime.now(timezone.utc).isoformat(),
        "coverage": {"credited_goals": len(goals), "goals_with_official_clip": len(available),
                     "descriptions_reviewed": reviewed, "sourced_event_records": len(observations)},
        "annotations": observations,
    }
    args.output.write_text(json.dumps(report, separators=(",", ":")) + "\n")
    print(json.dumps(report["coverage"]))


if __name__ == "__main__":
    main()
