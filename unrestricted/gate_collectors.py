"""Independent evidence acquisition contracts for Unrestricted G0-G8.

Each gate owns its source adapters and output schema. Collectors receive only
slate identifiers and their own source adapters; they never receive another
gate's evidence. A failed adapter is recorded locally and is never converted
into a negative player finding or a blocker for another gate.

G9 and G10 are decision/assembly stages and intentionally have no collectors.
"""
from __future__ import annotations

from copy import deepcopy
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from typing import Any, Callable, Mapping


@dataclass(frozen=True)
class SourceSpec:
    source_id: str
    source_name: str
    url_template: str
    purpose: str


@dataclass(frozen=True)
class GateSpec:
    gate_id: str
    responsibility: str
    required_fields: tuple[str, ...]
    sources: tuple[SourceSpec, ...]


NHL = "https://api-web.nhle.com/v1"
STATS = "https://api.nhle.com/stats/rest/en"
GATE_SPECS = (
    GateSpec("G0", "Goalie target and goalie-specific concessions",
             ("goalie_id", "goal_event_id", "shooter_hand", "shooter_position",
              "finishing_action", "goalie_target"),
             (SourceSpec("g0_goalie_game_log", "NHL goalie game log",
                         NHL + "/player/{goalie_id}/game-log/{season}/1",
                         "Goalie-specific appearance and goals-against history"),
              SourceSpec("g0_goal_concession_annotations", "Dated credited-goal replay/recap annotations",
                         "https://www.nhl.com/news/{matchup}-game-recap-{date}",
                         "Goalie-specific credited scoring route and concession detail"))),
    GateSpec("G1", "Complete eligible attacking-player population",
             ("game_id", "team", "player_id", "position", "line", "goalie_id", "lineup_status"),
             (SourceSpec("g1_rotowire_lineups", "RotoWire NHL starting lineups",
                         "https://www.rotowire.com/hockey/nhl-lineups.php",
                         "Projected and confirmed lineup, goalie, and player status"),
              SourceSpec("g1_nhl_roster_identity", "NHL team roster identity",
                         NHL + "/roster/{team}/current",
                         "Exact player ID and position reconciliation"))),
    GateSpec("G2", "Individual shooter archetype and scoring history",
             ("player_id", "goal_event_id", "finishing_action", "scoring_context"),
             (SourceSpec("g2_nhl_skater_game_log", "NHL skater game log",
                         NHL + "/player/{player_id}/game-log/{season}/2",
                         "Player-specific dated scoring history"),
              SourceSpec("g2_hockey_reference_scoring", "Hockey-Reference player scoring log",
                         "https://www.hockey-reference.com/players/{player_slug}/gamelog/{season}/",
                         "Independent player scoring-history cross-check"))),
    GateSpec("G3", "Shooter handedness",
             ("player_id", "shoots", "source_url", "observed_at"),
             (SourceSpec("g3_nhl_stats_bios", "NHL Stats skater bios",
                         STATS + "/skater/bios?cayenneExp=seasonId={season_id}&limit=-1&start=0",
                         "Player shooting-hand identity"),
              SourceSpec("g3_nhl_player_landing", "NHL player profile",
                         NHL + "/player/{player_id}/landing",
                         "Per-player fallback when batch bio is missing or ambiguous"))),
    GateSpec("G4", "Finishing mechanism and goalie net-entry route",
             ("game_id", "event_id", "player_id", "shot_type", "goalie_id", "goal_zone", "result"),
             (SourceSpec("g4_moneypuck_shot_events", "MoneyPuck shot-event archive",
                         "https://peter-tanner.com/moneypuck/downloads/shots_{season_start}.zip",
                         "Independent event-level shot type and goalie-linked event context"),
              SourceSpec("g4_goal_replay", "Edgehalla credited-goal replay",
                         "https://www.edgehalla.com/nhl/goals/replay/{game_id}-{event_id}-{player_slug}",
                         "Independent goal video/replay evidence for the finishing mechanism and goal-mouth route"))),
    GateSpec("G5", "Current line deployment and special-teams assignment",
             ("game_id", "player_id", "line", "pp_unit", "status", "observed_at"),
             (SourceSpec("g5_dailyfaceoff_lines", "Daily Faceoff line combinations",
                         "https://www.dailyfaceoff.com/teams/{team_slug}/line-combinations",
                         "Current line-combination and special-teams deployment"),
              SourceSpec("g5_hockeyinsights_lineups", "Hockey Insights lineup snapshot",
                         "https://hockeyinsights.ca/data/lineups/{team}.json",
                         "Independent dated line/PP deployment cross-check"))),
    GateSpec("G6", "Opponent defensive interaction and breakdown",
             ("game_id", "defending_team", "defender_id", "coverage_action", "breakdown", "source_event_id"),
             (SourceSpec("g6_naturalstattrick_defense", "Natural Stat Trick team/player defense",
                         "https://www.naturalstattrick.com/teamtable.php",
                         "Opponent defensive deployment and on-ice context"),
              SourceSpec("g6_moneypuck_defense_events", "MoneyPuck event-level shot data",
                         "https://peter-tanner.com/moneypuck/downloads/shots_{season_start}.zip",
                         "Independent event context for defensive interaction"))),
    GateSpec("G7", "Puck creation and setup-to-finisher chain",
             ("goal_event_id", "finisher_id", "assist1_player_id", "assist2_player_id",
              "delivery", "origin"),
             (SourceSpec("g7_espn_game_report", "ESPN NHL game report",
                         "https://www.espn.com/nhl/recap/_/gameId/{game_id}",
                         "Independent narrative of creation and finishing sequence"),
              SourceSpec("g7_nhl_play_by_play_assists", "NHL official play-by-play",
                         NHL + "/gamecenter/{game_id}/play-by-play",
                         "Official credited assists joined to the same goal event"))),
    GateSpec("G8", "Finishing ownership and shared/independent recipients",
             ("game_id", "player_id", "goal_event_id", "scorer_role", "shared_finisher_ids"),
             (SourceSpec("g8_nhl_boxscore", "NHL official game boxscore",
                         NHL + "/gamecenter/{game_id}/boxscore",
                         "Dressed-player and credited scoring ownership"),
              SourceSpec("g8_nhl_player_scoring_log", "NHL player scoring log",
                         NHL + "/player/{player_id}/game-log/{season}/2",
                         "Independent player-level goal/assist credit history"))),
)

SPEC_BY_GATE = {spec.gate_id: spec for spec in GATE_SPECS}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def collect_gate_evidence(
    slate_date: str,
    stage: str,
    game_ids: list[str],
    player_ids: list[str],
    adapters: Mapping[str, Callable[..., Mapping[str, Any]]],
    as_of: str | None = None,
) -> dict[str, dict[str, Any]]:
    """Run each gate's own adapters independently and preserve source receipts.

    Adapter contract:
      adapter(slate_date=..., stage=..., game_ids=..., player_ids=...)
      -> {"records": [...], "source_url": "...", "observed_at": "...",
          "status": "COLLECTED" | "EMPTY", optional "details": {...}}

    A source adapter is never passed another gate's payload. Errors remain
    local to that source and do not remove any other gate's records.
    """
    if stage not in {"projected", "confirmed"}:
        raise ValueError("stage must be projected or confirmed")
    base = {
        "slate_date": slate_date,
        "stage": stage,
        "game_ids": list(game_ids),
        "player_ids": list(player_ids),
        "as_of": as_of,
    }
    output: dict[str, dict[str, Any]] = {}
    for spec in GATE_SPECS:
        gate = {
            "gate_id": spec.gate_id,
            "responsibility": spec.responsibility,
            "required_fields": list(spec.required_fields),
            "records": [],
            "receipts": [],
            "source_errors": [],
            "status": "NO_SOURCE_ADAPTERS",
        }
        for source in spec.sources:
            adapter = adapters.get(source.source_id)
            if adapter is None:
                gate["source_errors"].append({
                    "source_id": source.source_id,
                    "source_name": source.source_name,
                    "error": "adapter_not_registered",
                })
                continue
            try:
                result = adapter(**deepcopy(base))
                if not isinstance(result, Mapping):
                    raise TypeError("adapter result must be a mapping")
                records = result.get("records", [])
                if not isinstance(records, list):
                    raise TypeError("adapter records must be a list")
                source_url = result.get("source_url")
                observed_at = result.get("observed_at")
                if records and (not isinstance(source_url, str) or not source_url.startswith("https://")):
                    raise ValueError("records require an HTTPS source_url")
                if records and (not isinstance(observed_at, str) or not observed_at.strip()):
                    raise ValueError("records require observed_at")
                if any(not isinstance(row, Mapping) for row in records):
                    raise TypeError("every evidence record must be a mapping")
                observed = datetime.fromisoformat(observed_at.replace("Z", "+00:00")) if observed_at else None
                if observed is not None and observed.tzinfo is None:
                    raise ValueError("observed_at must include a timezone")
                if as_of:
                    cutoff = datetime.fromisoformat(as_of.replace("Z", "+00:00"))
                    if cutoff.tzinfo is None:
                        raise ValueError("as_of must include a timezone")
                    if observed and observed > cutoff:
                        raise ValueError("source receipt was observed after the run cutoff")
                for row in records:
                    missing_fields = sorted(set(spec.required_fields) - set(row))
                    gate["records"].append({
                        **row,
                        "_gate_source_id": source.source_id,
                        "_gate_source_url": source_url,
                        "_gate_observed_at": observed_at,
                        "_gate_missing_fields": missing_fields,
                        "_gate_record_complete": not missing_fields,
                    })
                gate["receipts"].append({
                    "source_id": source.source_id,
                    "source_name": source.source_name,
                    "source_url": source_url,
                    "observed_at": observed_at,
                    "status": result.get("status", "COLLECTED" if records else "EMPTY"),
                    "record_count": len(records),
                    "details": dict(result.get("details") or {}),
                })
            except Exception as exc:  # preserve one source failure; continue others
                gate["source_errors"].append({
                    "source_id": source.source_id,
                    "source_name": source.source_name,
                    "error": f"{type(exc).__name__}: {exc}",
                })
        if gate["records"]:
            gate["status"] = ("EVIDENCE_COLLECTED" if all(r["_gate_record_complete"] for r in gate["records"])
                              else "EVIDENCE_COLLECTED_PARTIAL")
        elif gate["receipts"]:
            gate["status"] = "SOURCES_CHECKED_NO_RECORDS"
        output[spec.gate_id] = gate
    return output


def source_plan() -> dict[str, Any]:
    """Machine-readable gate/source map for audits and tests."""
    return {
        spec.gate_id: {
            "responsibility": spec.responsibility,
            "required_fields": list(spec.required_fields),
            "sources": [asdict(source) for source in spec.sources],
        }
        for spec in GATE_SPECS
    }
