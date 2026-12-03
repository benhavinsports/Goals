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
        self.assertEqual(player_lines(html,'TOR'),(skaters,['Starting Goalie','Backup Goalie']))
        self.assertIsNone(player_lines(html,'FLA'))
        self.assertIsNone(player_lines(html.replace(' -- First17 Last17',''),'TOR'))
    def test_name_match_collision_is_not_last_write_wins(self):
        p={'firstName':{'default':'Jóe'},'lastName':{'default':'Test'},'id':1}
        self.assertIsNone(roster_index({'forwards':[p,dict(p,id=2)]})['joe test'])
