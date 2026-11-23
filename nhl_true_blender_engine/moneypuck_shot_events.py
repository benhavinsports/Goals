"""Second-provider NHL shot-event mechanism research.

MoneyPuck publishes season shot-event ZIP downloads on its data page. This
adapter uses only that published download URL (no website scraping), joins
shot records to official NHL game IDs/dates, and retains provider provenance.
It supplements official NHL play-by-play; it never replaces recent appearance,
goal-credit, or deployment evidence.
"""
from __future__ import annotations

import asyncio
import csv
import hashlib
import io
import zipfile
from datetime import datetime, timezone

import httpx

from .official_defense_coverage import conservative_zone, detailed_shot_origin_zone

SOURCE_TYPE = "MONEYPUCK_SHOT_EVENT_CSV"
SOURCE_PAGE = "https://moneypuck.com/data.htm"
DOWNLOAD_BASE = "https://peter-tanner.com/moneypuck/downloads/shots_"


def season_start_year(slate_date: str) -> int:
    year, month = int(slate_date[:4]), int(slate_date[5:7])
    return year if month >= 7 else year - 1


def _event_type(value: str | None) -> str | None:
    value = str(value or "").strip().upper().replace("_", " ")
    return {
        "GOAL": "goal",
        "SHOT": "shot-on-goal",
        "SHOT ON GOAL": "shot-on-goal",
        "MISS": "missed-shot",
        "MISSED SHOT": "missed-shot",
    }.get(value)


def normalize_moneypuck_rows(
    rows, *, game_dates, target_game_ids, target_player_ids, slate_date, source_url
):
    """Normalize source shot rows without inventing event dates or player IDs."""
    target_game_ids = {str(x) for x in target_game_ids}
    target_player_ids = {str(x) for x in target_player_ids}
    # MoneyPuck's season CSV uses shortened five-digit game IDs such as
    # "20156"; NHL's official schedule uses "2026020156". Resolve ONLY
    # against the actual independently fetched pre-slate NHL schedule.
    # A missing or ambiguous source ID is never guessed or promoted.
    shortened_official_ids = {}
    for official_id in target_game_ids:
        if (official_id in game_dates and len(official_id) == 10
                and official_id.isdigit() and official_id[4:6] in ('02', '03')):
            shortened_official_ids.setdefault(str(int(official_id[4:])),set()).add(official_id)
    output = {}
    seen = set()
    source_game_id_resolutions = {"short_provider_id_joined":0,
                                  "full_official_id_matched":0,
                                  "ambiguous_provider_id":0}
    rejected = {"unknown_game": 0, "future_or_slate_game": 0,
                "outside_player_pool": 0, "unusable_shot_type": 0,
                "unmapped_event": 0, "missing_coordinates": 0}

    for row_number, row in enumerate(rows, start=1):
        provider_gid = str(row.get("game_id") or "").strip()
        gid = provider_gid
        if gid not in target_game_ids:
            matches = (shortened_official_ids.get(provider_gid,set())
                       if provider_gid.isdigit() and len(provider_gid) in (5,6)
                       else set())
            if len(matches) != 1:
                rejected["unknown_game"] += 1
                if len(matches) > 1:
                    source_game_id_resolutions["ambiguous_provider_id"] += 1
                continue
            gid = next(iter(matches))
            source_game_id_resolutions["short_provider_id_joined"] += 1
        else:
            source_game_id_resolutions["full_official_id_matched"] += 1
        played = str(game_dates.get(gid) or "")
        if not played or played >= slate_date:
            rejected["future_or_slate_game"] += 1
            continue

        pid = str(row.get("shooterPlayerId") or "").strip()
        if pid not in target_player_ids:
            rejected["outside_player_pool"] += 1
            continue

        shot_type = str(row.get("shotType") or "").strip()
        if not shot_type or shot_type.lower() in ("unknown", "other", "nan", "none"):
            rejected["unusable_shot_type"] += 1
            continue

        event_type = _event_type(row.get("event"))
        if not event_type:
            rejected["unmapped_event"] += 1
            continue

        x_raw = row.get("arenaAdjustedXCord")
        y_raw = row.get("arenaAdjustedYCord")
        try:
            x = float(x_raw) if x_raw not in (None, "") else None
            y = float(y_raw) if y_raw not in (None, "") else None
        except (TypeError, ValueError):
            x = y = None
        zones = sorted(set(filter(None, (
            conservative_zone(x, y), detailed_shot_origin_zone(x, y)
        ))))
        if not zones:
            rejected["missing_coordinates"] += 1
            continue

        # shotID is provider identity when supplied. Otherwise preserve a
        # deterministic CSV-row identity; never label it an NHL event ID.
        source_record_id = str(row.get("shotID") or "").strip()
        if not source_record_id:
            stable = "|".join(str(row.get(k) or "") for k in (
                "game_id", "shooterPlayerId", "period", "time",
                "event", "shotType", "arenaAdjustedXCord",
                "arenaAdjustedYCord", "goalieIdForShot"
            ))
            source_record_id = hashlib.sha256(
                f"{row_number}|{stable}".encode("utf-8")
            ).hexdigest()[:24]

        key = (gid, pid, source_record_id)
        if key in seen:
            continue
        seen.add(key)
        event = {
            "playerId": pid,
            "shooterId": pid,
            "gameId": gid,
            "providerGameId": provider_gid,
            "providerGameIdResolvedOnlyAgainstNhlSchedule": True,
            "sourceRecordId": source_record_id,
            "date": played,
            "type": event_type,
            "shotType": shot_type,
            "originZones": zones,
            "period": row.get("period"),
            "sourceTimeSeconds": row.get("time"),
            "goalieId": str(row.get("goalieIdForShot") or "") or None,
            "x": x,
            "y": y,
            "sourceUrl": source_url,
            "sourceType": SOURCE_TYPE,
            "sourceIdentityIsDatasetRecordNotNhlEventId": True,
        }
        output.setdefault(pid, []).append(event)

    return output, {
        "normalizedEvents": sum(len(v) for v in output.values()),
        "playersWithEvents": len(output),
        "rejectedRows": rejected,
        "gameIdResolution": source_game_id_resolutions,
        "shortProviderIdsNotGuessedWithoutOfficialSchedule": True,
        "sourceType": SOURCE_TYPE,
        "sourcePage": SOURCE_PAGE,
        "sourceUrl": source_url,
        "sourceDateComesFromOfficialNhlScheduleJoin": True,
        "noFutureOrSlateDateRows": True,
        "blockedShotAttemptsNotIncludedByProvider": True,
        "notUsedForRecentPressureOrOfficialGoalReconciliation": True,
    }


async def collect_moneypuck_shot_mechanisms(
    slate_date, game_dates, target_game_ids, target_player_ids
):
    """Fetch the provider's listed season ZIP; failure is nonterminal."""
    season = season_start_year(slate_date)
    source_url = f"{DOWNLOAD_BASE}{season}.zip"
    errors = []
    for attempt in range(3):
        try:
            async with httpx.AsyncClient(
                timeout=75,
                follow_redirects=True,
                headers={"User-Agent": "NHLTrueBlenderResearch/1.0"}
            ) as client:
                response = await client.get(source_url)
                response.raise_for_status()
                archive = zipfile.ZipFile(io.BytesIO(response.content))
                csv_names = [n for n in archive.namelist()
                             if n.lower().endswith(".csv")]
                if not csv_names:
                    raise ValueError("MoneyPuck shot archive contains no CSV")
                # The season shot ZIP is expected to contain its shot table.
                csv_name = next((n for n in csv_names if "shot" in n.lower()),
                                csv_names[0])
                with archive.open(csv_name) as raw:
                    text = io.TextIOWrapper(raw, encoding="utf-8-sig", newline="")
                    reader = csv.DictReader(text)
                    required = {"game_id", "shooterPlayerId", "event", "shotType",
                                "period", "time", "arenaAdjustedXCord",
                                "arenaAdjustedYCord"}
                    missing = sorted(required - set(reader.fieldnames or []))
                    if missing:
                        raise ValueError(
                            "MoneyPuck shot CSV schema missing: " + ", ".join(missing)
                        )
                    normalized, coverage = normalize_moneypuck_rows(
                        reader,
                        game_dates=game_dates,
                        target_game_ids=target_game_ids,
                        target_player_ids=target_player_ids,
                        slate_date=slate_date,
                        source_url=source_url,
                    )
                coverage.update({
                    "status": "EVIDENCE_COLLECTED" if coverage["normalizedEvents"]
                                else "SOURCE_FETCHED_NO_MATCHING_EVENTS",
                    "archiveFile": csv_name,
                    "archiveBytes": len(response.content),
                    "observedAt": datetime.now(timezone.utc).isoformat(),
                    "providerArchiveAsOfNotAsserted": True,
                    "providerAttributionRequired": "MoneyPuck.com",
                })
                return normalized, coverage
        except (httpx.HTTPError, OSError, ValueError, zipfile.BadZipFile) as exc:
            errors.append(f"{type(exc).__name__}: {exc}")
            if attempt < 2:
                await asyncio.sleep(1.5 * (attempt + 1))

    return {}, {
        "status": "SOURCE_FETCH_FAILED",
        "sourceType": SOURCE_TYPE,
        "sourcePage": SOURCE_PAGE,
        "sourceUrl": source_url,
        "attempts": len(errors),
        "errors": errors,
        "failureIsNotGateElimination": True,
        "continueWithOtherProviders": True,
    }
