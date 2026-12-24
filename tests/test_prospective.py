import json
import unittest
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from unrestricted.prospective import freeze, score, LABELS, CORE
from unrestricted.ledger_handoff import credited_styles


class ProspectiveTests(unittest.TestCase):
    def setUp(self):
        self.day = '2026-12-26'
        self.now = datetime(2026, 12, 26, 17, tzinfo=timezone.utc)
        self.card = [['1','11'],['2','12'],['3','13']]
        self.groups = [dict(approach=label, vote=self.card) for label in LABELS]
        self.groups[-1]['vote'] = []
        self.five = dict(groups=self.groups,rule_sha256='rules',implementation_sha256='engine')
        self.result = dict(date=self.day, as_of=self.day+'T16:59:00Z', stage='projected',
            certified=True, pregame=True, run_id='first',input_sha256='input',
            official_input_capture=dict(scheduled_game_ids=['1','2','3']),
            games=[dict(game_id=g,start_utc=self.day+'T18:00:00Z') for g,p in self.card],
            core=[dict(game_id=g,player_id=p) for g,p in self.card],
            gate_trace=dict(G8=dict(records=[dict(game_id=g,player_id=p,advanced=True)
                                             for g,p in self.card]),
                G9=dict(records=[dict(full_slate_coverage=True,selected=self.card,
                                     five_approaches=self.five)])))

    def test_lock_once_and_grade_every_family(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            freeze(self.result,self.now,'sha','run',root)
            freeze(dict(self.result,run_id='later'),self.now,'sha2','run2',root)
            saved = next(root.glob('*.json'))
            original = saved.read_bytes()
            self.assertEqual(json.loads(original)['run_id'],'first')
            with patch('unrestricted.prospective.grade',return_value={'result':'LOSS'}) as grader:
                grades=score(root)['days'][0]['grades']
                self.assertEqual(grader.call_count,5)
                self.assertEqual(grades[CORE],'LOSS')
                self.assertEqual(grades[LABELS[-1]],'NO_SELECTION')
            self.assertEqual(original,saved.read_bytes())

    def test_partial_late_or_non_survivor_cannot_lock(self):
        with TemporaryDirectory() as temp:
            root=Path(temp)
            freeze(self.result,self.now.replace(hour=18),'sha','1',root)
            freeze(dict(self.result,pregame=False),self.now,'sha','2',root)
            self.groups[0]['vote']=[['1','99'],*self.card[1:]]
            freeze(self.result,self.now,'sha','3',root)
            self.assertFalse(list(root.iterdir()))

    def test_documented_slot_and_crease_actions(self):
        stamp='2026-12-20T14:00:00Z'
        source='https://www.nhl.com/news/game-recap'
        pbp='https://api-web.nhle.com/v1/gamecenter/123/play-by-play'
        goal=dict(type='goal',credited=True,emptyNet=False,shooterId=11,goalieId=3,gameId=123,
                  eventId=41,date='2026-12-18',published_at=stamp,source=source,official_source=pbp,
                  annotation_source=source,edgeAreaSource=source,edgeArea='low_slot',finishingAction='one_timer',
                  assist1PlayerId=13,assistEvidenceStatus='SUPPORTED',assistEvidenceSource=pbp,
                  assistEvidencePublishedAt=stamp)
        def read(**changes):
            return credited_styles([dict(goal,**changes)],{},'11',stamp)
        self.assertEqual(read()[0]['archetype'],'interior_receiver')
        self.assertEqual(read(edgeArea='crease',finishingAction='deflection',
                              officialShotType='tip-in')[0]['archetype'],'net_front_redirector')
        for changes in (dict(edgeArea='l_circle'),dict(assistEvidenceStatus='CONFLICT'),
                        dict(edgeAreaSource=None),dict(assist1PlayerId=11),
                        dict(assistEvidencePublishedAt='2026-12-22T12:00:00Z'),
                        dict(field_reviews=[dict(field='edgeArea')])):
            self.assertFalse(read(**changes))

    def test_later_review_cannot_enter_frozen_event(self):
        from unrestricted.ledger_handoff import profile_labels
        goal = dict(type='goal', credited=True, emptyNet=False, shooterId=11, goalieId=3,
                    gameId=123, eventId=41, date='2026-12-18', published_at='2026-12-19T12:00:00Z',
                    source='official', shooterArchetype='interior_receiver', shooterArchetypeSource='recap',
                    shooterArchetypePublishedAt='2026-12-24T10:00:00Z')
        for cutoff, count in [('2026-12-20T17:00:00Z',0), ('2026-12-24T12:00:00Z',1)]:
            self.assertEqual(len(profile_labels({}, {'goals':[goal]}, cutoff)), count)
            self.assertEqual(len(credited_styles([goal], {('123','41'):[goal]}, '11', cutoff)), count)
