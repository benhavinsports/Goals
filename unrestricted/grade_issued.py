"""Grade only issued cards in the Pages build. Never write into the selector inputs."""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path

from .nhl_official_inputs import NHL, normalize_goals, official_json, utc_now


def grade(card, fetch=official_json):
    core = card.get("core") or []
    if card.get("verified") is not True or len(core) not in (2, 3):
        return None
    if len({str(p["game_id"]) for p in core}) != len(core) or len(
            {str(p["player_id"]) for p in core}) != len(core):
        return None
    legs = []
    for player in core:
        gid, pid = str(player["game_id"]), str(player["player_id"])
        if not gid.isdigit() or not pid.isdigit():
            return None
        url = f"{NHL}/gamecenter/{gid}/play-by-play"
        game = fetch(url)
        if any(type(game[side].get("score")) is not int for side in ("homeTeam", "awayTeam")):
            return None
        if not any(str(row.get("playerId")) == pid for row in game.get("rosterSpots", [])):
            return None
        goals = normalize_goals(game, gid, card["date"], utc_now(), url)
        events = [g["eventId"] for g in goals if str(g["shooterId"]) == pid]
        legs.append(dict(game_id=gid, player_id=pid, events=events, source=url))
    hits = sum(bool(row["events"]) for row in legs)
    return dict(hits=hits, total=len(core), result="WIN" if hits == len(core) else "LOSS",
                legs=legs, run_id=card.get("run_id"))


def update(card):
    try:
        result = grade(card)
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        print("No reconciled final for", card.get("date"), type(exc).__name__)
        return
    if result:
        card["grade"] = result
        print(card["date"], result["hits"], "of", result["total"], result["result"])


def main():
    root = Path("site/data")
    archive = root / "unrestricted-history.json"
    latest = root / "unrestricted-core.json"
    cards = json.loads(archive.read_text())
    current = json.loads(latest.read_text())
    with ThreadPoolExecutor(max_workers=4) as workers:
        list(workers.map(update, cards))
    archive.write_text(json.dumps(cards, indent=2) + "\n")
    for card in cards:
        if (current.get("verified") and card["date"] == current["date"]
                and card.get("run_id") and card["run_id"] == current.get("run_id")
                and card.get("grade")):
            current["grade"] = card["grade"]
            latest.write_text(json.dumps(current, indent=2) + "\n")


if __name__ == "__main__":
    main()
