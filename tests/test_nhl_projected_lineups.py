import unittest
from unrestricted.nhl_projected_lineups import (ROTOWIRE, article_day, player_lines, projected_games, roster_index)

class ProjectedLineups(unittest.TestCase):
    def test_date_team_scope_and_all_eighteen_including_defense(self):
        team = '<p><strong>Maple Leafs projected lineup</strong></p>'
        skaters = [f'First{i} Last{i}' for i in range(18)]
        lines = [skaters[i:i+3] for i in (0,3,6,9)]+[skaters[i:i+2] for i in (12,14,16)]
        body=team+''.join('<p>'+' -- '.join(line)+'</p>' for line in lines)
        body+='<p>Starting Goalie</p><p>Backup Goalie</p><p>Scratched: Do Not Include</p>'
        html='<div class="nhl-c-article__date"><time datetime="2026-12-03T13:00:00">December 03, 2026</time></div>'
        html+='<div class="oc-c-markdown-stories">'+body+'</div>'
        self.assertEqual(article_day(html),'2026-12-03')
        parsed=player_lines(html,'TOR')
        self.assertEqual(parsed[:2],(skaters,['Starting Goalie','Backup Goalie']))
        units=parsed[2]
        self.assertEqual({unit for _,unit in units},{"F1","F2","F3","F4","D1","D2","D3"})
        self.assertEqual(len(units),18)
        self.assertIsNone(player_lines(html,'FLA'))
        self.assertIsNone(player_lines(html.replace(' -- First17 Last17',''),'TOR'))
    def test_name_match_collision_is_not_last_write_wins(self):
        p={'firstName':{'default':'Jóe'},'lastName':{'default':'Test'},'id':1}
        self.assertIsNone(roster_index({'forwards':[p,dict(p,id=2)]})['joe test'])

    def test_secondary_projection_must_match_exact_game_date_start_and_full_census(self):
        from datetime import datetime, timezone
        from unrestricted.nhl_projected_lineups import projected_markdown
        g={"game_id":"1","away_team":"FLA","home_team":"TOR","start_utc":"2026-12-04T00:00:00Z"}
        content=("# Tonight in the NHL (games dated 2026-12-03)\n"
                 "- Lineups and injuries updated: 2026-12-03 13:00:00 UTC\n"
                 "- Starting goalies updated: 2026-12-03 13:00:00 UTC\n"
                 "## Florida Panthers at Toronto Maple Leafs\n"
                 "Game date and time: 2026-12-03 19:00\n"
                 "- First Goalie (FLA), Unconfirmed\n- Second Goalie (TOR), Confirmed\n")
        for team,prefix in (("Florida Panthers","Fla"),("Toronto Maple Leafs","Tor")):
            content+=f"### {team}\n"
            for idx,chunk in enumerate((range(0,3),range(3,6),range(6,9),range(9,12),
                                        range(12,14),range(14,16),range(16,18))):
                content+=f"{1+idx%4}. "+' -- '.join(f"{prefix} Player{x}" for x in chunk)+"\n"
        as_of=datetime(2026,12,3,15,tzinfo=timezone.utc)
        self.assertIn("1",projected_markdown(content,[g],"2026-12-03",as_of))
        self.assertFalse(projected_markdown(content.replace("19:00","20:00"),[g],"2026-12-03",as_of))
        self.assertFalse(projected_markdown(content.replace("13:00:00","18:00:00"),[g],"2026-12-03",as_of))
        self.assertFalse(projected_markdown(content.replace(" -- Tor Player17",""),[g],"2026-12-03",as_of))

    def test_live_projected_intake_uses_rotowire_and_official_roster_identity(self):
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
            self.assertEqual(url, ROTOWIRE)
            return html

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
        self.assertEqual(urls, [ROTOWIRE])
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
        self.assertEqual(by_id["11"]["projected_units"], ["PP:PP1"])
        self.assertEqual(by_id["14"]["projected_units"], ["PP:PP2"])
        self.assertEqual(by_id["22"]["projected_units"], ["PP:PP1"])
        self.assertEqual(by_id["24"]["availability"], "QUESTIONABLE")
        self.assertEqual(by_id["11"]["goalie"], "902")
        self.assertEqual(by_id["21"]["goalie"], "901")
        self.assertTrue(all(p["source"] == ROTOWIRE for p in roster))
        self.assertFalse(any("NHL.com" in str(issue) or "BTL" in str(issue) for issue in issues))
