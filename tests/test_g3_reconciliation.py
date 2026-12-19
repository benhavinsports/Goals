import unittest
from unrestricted.run_g0_g10 import saved_g3_events, utc_instant


class SavedConcessions(unittest.TestCase):
    row = dict(gameId='2026020031', eventId='826', goalie_id='8480022',
               shooter_id='8474716', position='D', hand='R', date='2026-10-03',
               source='https://api-web.nhle.com/v1/gamecenter/2026020031/play-by-play',
               evidence_status='verified_event_as_listed_in_saved_G3_trace')

    def recover(self, events, known=(), stamp='2026-12-12'):
        return saved_g3_events(events, '8480022', set(known), utc_instant('2026-12-13T16:00:00Z'),
                               '2026-12-13', stamp)

    def test_missing_bucket_with_other_pbp_coverage(self):
        self.assertEqual(self.recover([self.row, self.row], [('2026020031','827')]),
                         {('2026020031','826'): 'R-D'})

    def test_existing_event_not_double_counted(self):
        self.assertFalse(self.recover([self.row], [('2026020031','826')]))

    def test_conflicting_saved_rows_not_used(self):
        for change in (dict(position='F'), dict(shooter_id='9'), dict(hand='L')):
            self.assertFalse(self.recover([self.row, {**self.row, **change}]))

    def test_no_unverified_hand_only_or_wrong_goalie_credit(self):
        for change in (dict(position=''), dict(goalie_id='other'), dict(evidence_status='pending'),
                       dict(source=''), dict(credited=False), dict(hand=None), dict(emptyNet=True),
                       dict(eventId=None), dict(shooter_id=None)):
            self.assertFalse(self.recover([{**self.row, **change}]), change)

    def test_reject_late_or_undated(self):
        for stamp in (None,'2026-12-13','2026-12-13T16:00:01Z'):
            self.assertFalse(self.recover([self.row], stamp=stamp))
        for change in (dict(date='2026-12-13'), dict(date=None),
                       dict(observed_at='2026-12-13T16:00:01Z'), dict(published_at='invalid')):
            self.assertFalse(self.recover([{**self.row, **change}]), change)
