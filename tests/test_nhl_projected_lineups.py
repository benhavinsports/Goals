import unittest
from unrestricted.nhl_projected_lineups import ROTOWIRE, ROTOWIRE_ADV, _resolve_roster_player, projected_games

class ProjectedLineups(unittest.TestCase):
    def test_abbreviated_name_resolution_never_guesses_a_collision(self):
        def player(pid, first, last):
            return {
                "id": str(pid),
                "firstName": {"default": first},
                "lastName": {"default": last},
            }
        entries = [player(1, "John", "Smith"), player(2, "James", "Smith")]
        self.assertIsNone(_resolve_roster_player("J. Smith", entries))
        self.assertEqual(
            _resolve_roster_player("A. Finnie", [player(3, "Alex", "Finnie")])["id"],
            "3",
        )

    def test_live_projected_intake_uses_rotowire_and_official_roster_identity(self):
        advanced_html = """
        <html><body>
        <h1>DraftKings NHL DFS Matchups &amp; Advanced Stats - Dec. 05, 2026</h1>
        <h2>Line 1</h2>
        <table>
          <tr><th>NAME</th><th>TEAM</th><th>POS</th><th>TOI</th></tr>
          <tr><td>Alex Finnie</td><td>DET</td><td>C</td><td>14:00</td></tr>
          <tr><td>Moritz Seider</td><td>DET</td><td>LD</td><td>23:00</td></tr>
          <tr><td>Pavel Zacha</td><td>BOS</td><td>C</td><td>15:00</td></tr>
        </table>
        <h2>Line 2</h2>
        <table>
          <tr><th>NAME</th><th>TEAM</th><th>POS</th><th>TOI</th></tr>
          <tr><td>Morgan Geekie</td><td>BOS</td><td>RW</td><td>14:00</td></tr>
        </table>
        </body></html>
        """

        html = """
        <html><body>
        <h1>Starting NHL lineups for December 5, 2026</h1>
        <div>
          <p>1:00 PM ET</p><p>DET</p><p>BOS</p>
          <p>Red Wings (10-15-3)</p><p>Bruins (16-10-1)</p>
          <p>John Gibson</p><p>Confirmed</p>
          <p>POWER PLAY #1</p><p>C</p><p>A. Finnie</p>
          <p>LW</p><p>A. DeBrincat</p>
          <p>POWER PLAY #2</p><p>C</p><p>J.T. Compher</p>
          <p>INJURIES</p><p>C</p><p>M. Appleton OUT</p>
          <p>D</p><p>S. Edvinsson IR</p>
          <p>Jeremy Swayman</p><p>Confirmed</p>
          <p>POWER PLAY #1</p><p>C</p><p>P. Zacha</p>
          <p>RW</p><p>M. Geekie</p>
          <p>POWER PLAY #2</p><p>C</p><p>M. Poitras</p>
          <p>INJURIES</p><p>D</p><p>P. Lindholm DTD</p>
        </div></body></html>
        """

        def player(pid, first, last, position="C"):
            return {
                "id": str(pid),
                "firstName": {"default": first},
                "lastName": {"default": last},
                "positionCode": position,
                "shootsCatches": "R",
            }

        det = {
            "forwards": [
                player(11, "Alex", "Finnie"),
                player(12, "Alex", "DeBrincat", "R"),
                player(13, "Mason", "Appleton"),
                player(14, "J.T.", "Compher"),
            ],
            "defensemen": [
                player(15, "Moritz", "Seider", "D"),
                player(16, "Simon", "Edvinsson", "D"),
            ],
            "goalies": [player(901, "John", "Gibson", "G")],
        }
        bos = {
            "forwards": [
                player(21, "Pavel", "Zacha"),
                player(22, "Morgan", "Geekie", "R"),
                player(23, "Matthew", "Poitras"),
            ],
            "defensemen": [
                player(24, "Philip", "Lindholm", "D"),
                player(25, "Charlie", "McAvoy", "D"),
            ],
            "goalies": [player(902, "Jeremy", "Swayman", "G")],
        }
        urls = []
        def fetch_html(url):
            urls.append(url)
            if url == ROTOWIRE:
                return html
            if url == ROTOWIRE_ADV:
                return advanced_html
            raise AssertionError(url)

        def fetch_roster(url):
            if url.endswith("/DET/current"):
                return det  # The live NHL endpoint returns a raw roster object.
            if url.endswith("/BOS/current"):
                return {"data": bos}
            raise AssertionError(url)

        capture = {
            "date": "2026-12-05",
            "official_schedule": [{
                "game_id": "2026120501",
                "date": "2026-12-05",
                "away_team": "DET",
                "home_team": "BOS",
                "start_utc": "2026-12-05T18:00:00Z",
                "game_state": "FUT",
            }],
        }
        games, roster, issues = projected_games(
            capture,
            fetch_html=fetch_html,
            fetch_roster=fetch_roster,
            observed_at=lambda: "2026-12-05T15:00:00Z",
        )
        self.assertEqual(urls, [ROTOWIRE, ROTOWIRE_ADV])
        self.assertEqual(len(games), 1, issues)
        game = games[0]
        self.assertEqual(game["away_goalie"], "901")
        self.assertEqual(game["home_goalie"], "902")
        self.assertEqual(game["away_goalie_status"], "CONFIRMED")
        self.assertEqual(game["source"], ROTOWIRE)
        self.assertFalse(game["confirmed"])
        self.assertNotIn("13", game["away_skater_ids"])
        self.assertNotIn("16", game["away_skater_ids"])
        self.assertIn("14", game["away_skater_ids"])
        by_id = {p["player_id"]: p for p in roster}
        self.assertEqual(by_id["11"]["projected_units"], ["EV:F1", "PP:PP1"])
        self.assertEqual(by_id["11"]["unit_source_by_unit"]["EV:F1"], ROTOWIRE_ADV)
        self.assertEqual(by_id["11"]["unit_source_by_unit"]["PP:PP1"], ROTOWIRE)
        self.assertEqual(by_id["11"]["deployment_source"], ROTOWIRE_ADV)
        self.assertEqual(by_id["11"]["deployment_source_published_at"], advanced_observed)
        self.assertTrue(by_id["11"]["deployment_source_complete"])
        self.assertEqual(by_id["15"]["projected_units"], ["EV:D1"])
        self.assertEqual(by_id["14"]["projected_units"], ["PP:PP2"])
        self.assertEqual(by_id["22"]["projected_units"], ["EV:F2", "PP:PP1"])
        self.assertEqual(by_id["24"]["availability"], "QUESTIONABLE")
        self.assertEqual(by_id["11"]["goalie"], "902")
        self.assertEqual(by_id["21"]["goalie"], "901")
        self.assertTrue(all(p["source"] == ROTOWIRE for p in roster))
        self.assertFalse(any("NHL.com" in str(issue) or "BTL" in str(issue) for issue in issues))
