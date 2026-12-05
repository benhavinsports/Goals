import unittest
from unrestricted.nhl_projected_lineups import article_day, player_lines, roster_index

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
