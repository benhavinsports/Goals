import unittest
from unrestricted.goal_scorer_dna_rules import align, assemble, resolve
base=('rebound_finisher','l','put_back','crease','ev','','','')
def row(game,shooter,goalie, sig=base,date='2026-12-01'):
    return (date,(game,'200',shooter,goalie),'D',sig)
def evaluate(ours,theirs,units=None):
    if units is None:units={'ev':[{'unit':'EV:F1'}]}
    return align(ours,theirs,units,game='now',date='2026-12-16',player='candidate',goalie='target',defending_team='D',slate_games={'today-elsewhere'})
class TestDNA(unittest.TestCase):
    def test_real_selection_replacement_and_core(self):
        routes=evaluate([row('own','candidate','other')],[row('against','other','target')])
        self.assertEqual(len(routes),1)
        picks,trace=resolve(['now','second','third'],{'now':{'candidate':routes}},
                            {'now':'previous','second':'P2','third':'P3'})
        self.assertEqual(trace['now']['reason'],'unique_goalie_specific_dna')
        self.assertEqual(assemble(picks,lambda n:3<=n<=4),[('now','candidate'),('second','P2'),('third','P3')])
    def test_empty_matchup_nomination(self):
        self.assertEqual(resolve(['now'],{'now':{'a':[{'depth':5}]}},{})[0],{'now':'a'})
    def test_same_event_no_self_match(self):
        x=row('own','candidate','target')
        self.assertFalse(evaluate([x],[x]))
    def test_no_wrong_goalie_or_wrong_shooter(self):
        self.assertFalse(evaluate([row('own','other','other')],[row('against','other','target')]))
        self.assertFalse(evaluate([row('own','candidate','other')],[row('against','other','wrong')]))
    def test_no_future_same_day_or_slate_event(self):
        for game,date in [('old','2026-12-17'),('earlier','2026-12-16'),('now','2026-12-01'),('today-elsewhere','2026-12-01')]:
            self.assertFalse(evaluate([row(game,'candidate','other',date=date)],[row('against','other','target')]))
    def test_lane_or_strength_alone_does_not_qualify(self):
        self.assertFalse(evaluate([row('own','candidate','other')],[row('against','other','target',base[:2]+('wrist',)+base[3:])]))
        self.assertFalse(evaluate([row('own','candidate','other')],[row('against','other','target')],{'pp':[{'unit':'PP:PP1'}]}))
    def test_conflicting_target_does_not_override(self):
        a=base[:5]+('glove_side','','')
        b=base[:5]+('blocker_side','','')
        self.assertFalse(evaluate([row('own','candidate','other',a)],[row('against','other','target',b)]))
    def test_unknown_is_not_inferred(self):
        x=evaluate([row('own','candidate','other')],[row('against','other','target')])[0]
        self.assertEqual((x['depth'],x['goalie_target'],x['current_opportunity']),(5,'unknown','unverified'))
    def test_no_tie_break_by_frequency_or_name(self):
        picks,trail=resolve(['now'],{'now':{'a':[{'depth':5}],'z':[{'depth':5}]*5}},{'now':'previous'})
        self.assertEqual(picks,{'now':'previous'})
        self.assertEqual(trail['now']['reason'],'dna_tie_native_fallback')
    def test_no_forced_core_or_duplicate(self):
        self.assertEqual(assemble({'a':'p','b':'q'},lambda n:3<=n<=4),[])
        self.assertEqual(assemble({'a':'p','b':'p','c':'q'},lambda n:3<=n<=4),[])
if __name__=='__main__':unittest.main()
