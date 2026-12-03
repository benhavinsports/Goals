"""Source-fidelity checks: late eligible skaters, real goal-vs-shot evidence.

These tests validate implementation details only, never a successful Core.
"""
import asyncio
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from nhl_true_blender_engine.official_dressed import (
    certified_dressed_ids, collect_official_dressed)
from nhl_true_blender_engine.engine import (
    _route_vector, _dominates, release_matched_to_g0_target)


def receipt(data, url="https://api-web.nhle.com/test"):
    return {"data": data, "sourceUrl": url,
            "observedAt": datetime.now(timezone.utc).isoformat()}


class LateOfficialRosterTests(unittest.TestCase):
    def fixture(self):
        now = datetime.now(timezone.utc)
        start = (now + timedelta(hours=3)).isoformat()
        players = {}
        spots = []
        for team, team_id, base in (("BUF", 7, 1000), ("TBL", 14, 2000)):
            players[team] = [{"id": str(base+i), "name": "Official player",
                              "position": "C", "availability": "UNVERIFIED"}
                             for i in range(15)]
            spots += [{"playerId": base+i, "teamId": team_id,
                       "positionCode": "C", "firstName": {"default": "Official"},
                       "lastName": {"default": "Player"}} for i in range(15)]
            spots.append({"playerId": base+99, "teamId": team_id,
                          "positionCode": "G"})
        game = {
            "id": "2026020456", "startUTC": start, "gameState": "PRE",
            "away": "BUF", "home": "TBL", "awayTeamId": 7,
            "homeTeamId": 14,
            "rosters": {
                team: {"data": {"players": list(rows),
                                "goalies": [{"id": "1099" if team == "BUF" else "2099"}]}}
                for team, rows in players.items()}}
        # The real game roster includes one newly registered skater missing
        # from the general current team roster.
        spots.append({"playerId": 99999, "teamId": 7, "positionCode": "C",
                      "firstName": {"default": "Late"},
                      "lastName": {"default": "Recall"}})
        response = {
            "data": {"id": game["id"], "gameState": "PRE", "rosterSpots": spots},
            "observedAt": now.isoformat(),
            "url": f"https://api-web.nhle.com/v1/gamecenter/{game['id']}/play-by-play"}
        return game, response

    def test_verified_late_game_skater_is_retained_by_g2(self):
        game, response = self.fixture()
        ids, status = certified_dressed_ids(game, response)
        self.assertEqual(status, "OFFICIAL_PREPUCK_DRESSED_ROSTER_VERIFIED")
        self.assertIn("99999", ids["BUF"])

        class Client:
            async def play_by_play(self, unused):
                return response

        snapshot = {"games": [game]}
        ingested = []
        with patch("nhl_true_blender_engine.official_dressed.ingest",
                   side_effect=lambda con, row: ingested.append(row)):
            summary = asyncio.run(collect_official_dressed(
                Client(), None, snapshot, game["startUTC"][:10], "CONFIRMED"))
        self.assertEqual(summary["games"][0]["lateOfficialRosterSkatersRecovered"], 1)
        self.assertTrue(any(x["id"] == "99999"
                            for x in game["rosters"]["BUF"]["data"]["players"]))
        self.assertTrue(any(x["player_id"] == "99999"
                            and x["kind"] == "PLAYER_STATUS" for x in ingested))

    def test_unverifiable_late_player_is_not_assigned_team(self):
        game, response = self.fixture()
        response["data"]["rosterSpots"][-1]["teamId"] = 999
        ids, status = certified_dressed_ids(game, response)
        self.assertIsNone(ids)
        self.assertEqual(status, "UNRECONCILED_OFFICIAL_GAME_ROSTER_IDENTITIES")


class ScorerMechanismChainTests(unittest.TestCase):
    def test_multi_origin_uses_verified_goal_concessions(self):
        weak = {"L_CIRCLE": {"shotsAgainst": 50, "goalsAgainst": 12,
                             "leagueSavePctgPercentile": 0.10},
                "R_CIRCLE": {"shotsAgainst": 50, "goalsAgainst": 8,
                             "leagueSavePctgPercentile": 0.25}}
        defender = {"zoneConcessions": {
            "L_CIRCLE": {"independentGoalConcessionReview": True,
                         "goalsAgainst": 10, "goalsAgainstPerGame": 1.1},
            "R_CIRCLE": {"independentGoalConcessionReview": True,
                         "goalsAgainst": 5, "goalsAgainstPerGame": .5}}}
        player = {"id": "123", "release": receipt({
            "zone": "R_CIRCLE", "archetype": "wrist shot",
            "attempts": 24, "ownedGoals": 2,
            "allRoutes": [{"zone": "L_CIRCLE", "sog": 18, "ownedGoals": 2},
                          {"zone": "R_CIRCLE", "sog": 24, "ownedGoals": 2}]})}
        result = release_matched_to_g0_target(
            player, receipt({"weakZones": weak}), receipt(defender),
            goalie_goal_zones=["L_CIRCLE"])
        self.assertEqual(result["release"]["data"]["zone"], "L_CIRCLE")
        self.assertEqual(result["release"]["data"]["tonightRouteSelectionBasis"],
                         "ONLY_SOURCE_SUPPORTED_CREDITED_GOAL_ORIGIN")

    def test_shot_only_weak_zone_cannot_select_scorer_route(self):
        player = {"id": "123", "release": receipt({
            "zone": "R_CIRCLE", "attempts": 24, "ownedGoals": 2,
            "allRoutes": [{"zone": "L_CIRCLE", "sog": 18, "ownedGoals": 2},
                          {"zone": "R_CIRCLE", "sog": 24, "ownedGoals": 2}]})}
        result = release_matched_to_g0_target(
            player, receipt({"weakZones": {"L_CIRCLE": {"shotsAgainst": 80}}}),
            receipt({"zoneConcessions": {}}), goalie_goal_zones=[])
        self.assertEqual(result["release"]["data"]["zone"], "R_CIRCLE")
        self.assertIsNone(result["release"]["data"].get("g0MatchedCreditedGoalOrigin"))

    def test_multiple_credited_goal_routes_remain_unresolved(self):
        player = {"id": "123", "release": receipt({
            "zone": "R_CIRCLE", "attempts": 24, "ownedGoals": 2,
            "allRoutes": [{"zone": "L_CIRCLE", "sog": 18, "ownedGoals": 2},
                          {"zone": "R_CIRCLE", "sog": 24, "ownedGoals": 2}]})}
        result = release_matched_to_g0_target(
            player, receipt({"weakZones": {}}), receipt({"zoneConcessions": {}}),
            goalie_goal_zones=["L_CIRCLE","R_CIRCLE"])
        self.assertTrue(result["release"]["data"]["tonightRouteUnresolved"])

    def test_g16_goal_concessions_not_shot_attempts(self):
        goalie = {"shotsAgainst": 45, "goalsAgainst": 10,
                  "leagueSavePctgPercentile": .25}
        base = {"opponentGoalieZone": goalie,
                "goalieProfileSourceUrl": "https://api-web.nhle.com/g",
                "defensiveCoverageSourceUrl": "https://api-web.nhle.com/d",
                "goalieStatus": "CONFIRMED", "deploymentStatus": "PROJECTED"}
        only_shots = {**base, "opponentDefenseZone": {
            "positiveConcessionBases": ["ATTEMPTS_AGAINST_PEER"],
            "attemptsPerGame": 44, "peerMedianAttemptsPerGame": 22}}
        self.assertIsNone(_route_vector(only_shots))
        goal_route = {**base, "opponentDefenseZone": {
            "independentGoalConcessionReview": True,
            "positiveConcessionBases": ["GOALS_AGAINST_PEER"],
            "goalsAgainstPerGame": .8,
            "peerMedianGoalsAgainstPerGame": .4,
            "goalsAgainst": 8, "gameCount": 10}}
        self.assertIsNotNone(_route_vector(goal_route))


if __name__ == "__main__":
    unittest.main()
