from nhl_true_blender_engine.moneypuck_shot_events import (
    SOURCE_TYPE,
    normalize_moneypuck_rows,
)
from nhl_true_blender_engine.shooter_mechanism import mechanism_events


def test_moneypuck_shot_rows_are_joined_to_official_pregame_game_and_player():
    url = "https://peter-tanner.com/moneypuck/downloads/shots_2026.zip"
    rows = [
        {
            "game_id": "2026020001",
            "shooterPlayerId": "8470001",
            "event": "SHOT",
            "shotType": "Wrist",
            "period": "1",
            "time": "120",
            "arenaAdjustedXCord": "80",
            "arenaAdjustedYCord": "5",
            "goalieIdForShot": "8470002",
            "shotID": "mp-shot-1",
        },
        {
            "game_id": "2026020002",
            "shooterPlayerId": "8470001",
            "event": "GOAL",
            "shotType": "Snap",
            "period": "2",
            "time": "600",
            "arenaAdjustedXCord": "80",
            "arenaAdjustedYCord": "5",
            "shotID": "mp-shot-future",
        },
        {
            "game_id": "2026020001",
            "shooterPlayerId": "8479999",
            "event": "SHOT",
            "shotType": "Slap",
            "period": "1",
            "time": "400",
            "arenaAdjustedXCord": "80",
            "arenaAdjustedYCord": "5",
            "shotID": "mp-shot-outside-pool",
        },
    ]
    grouped, coverage = normalize_moneypuck_rows(
        rows,
        game_dates={"2026020001": "2026-11-20", "2026020002": "2026-11-21"},
        target_game_ids={"2026020001", "2026020002"},
        target_player_ids={"8470001"},
        slate_date="2026-11-21",
        source_url=url,
    )
    assert coverage["normalizedEvents"] == 1
    assert coverage["playersWithEvents"] == 1
    event = grouped["8470001"][0]
    assert event["sourceType"] == SOURCE_TYPE
    assert event["sourceRecordId"] == "mp-shot-1"
    assert event["type"] == "shot-on-goal"
    assert event["shotType"] == "Wrist"
    assert event["originZones"] == ["Low Slot"]
    assert event["sourceIdentityIsDatasetRecordNotNhlEventId"] is True


def test_mechanism_validator_accepts_both_providers_without_conflating_ids():
    url = "https://peter-tanner.com/moneypuck/downloads/shots_2026.zip"
    moneypuck = {
        "shooterId": "8470001",
        "playerId": "8470001",
        "gameId": "2026020001",
        "sourceRecordId": "mp-row-1",
        "sourceIdentityIsDatasetRecordNotNhlEventId": True,
        "sourceType": SOURCE_TYPE,
        "date": "2026-11-20",
        "type": "shot-on-goal",
        "shotType": "Wrist",
        "sourceUrl": url,
        "x": 80,
        "y": 5,
    }
    nhl = {
        "shooterId": "8470001",
        "playerId": "8470001",
        "gameId": "2026020001",
        "eventId": "45",
        "date": "2026-11-20",
        "type": "goal",
        "shotType": "Snap",
        "sourceUrl": "https://api-web.nhle.com/v1/gamecenter/2026020001/play-by-play",
    }
    result = mechanism_events([moneypuck, nhl], "8470001", "2026-11-21")
    assert {row["shotType"] for row in result} == {"Wrist", "Snap"}
    assert {row["sourceType"] for row in result} == {
        SOURCE_TYPE,
        "OFFICIAL_NHL_DATED_PBP_SHOT_MECHANISM",
    }
    assert all(row["date"] < "2026-11-21" for row in result)
    mp_row = next(row for row in result if row["sourceType"] == SOURCE_TYPE)
    assert mp_row["sourceIdentityIsDatasetRecordNotNhlEventId"] is True
