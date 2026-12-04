import unittest

from nhl_true_blender_engine.engine import compare_g0_shared_official_pbp


def profile(goalie_id, counts, *, sample_games=10, zones=None):
    games=[f"{goalie_id}-game-{i}" for i in range(sample_games)]
    areas={}
    for zone,count in (zones or {"LOW_SLOT":counts}).items():
        events=[]
        for i in range(count):
            events.append({
                "goalieId":goalie_id,
                "gameId":games[i],
                "eventId":f"{goalie_id}-{zone}-{i}",
                "date":"2026-11-20",
                "shotType":"Wrist",
                "shotOrigin":zone,
                "sourceUrl":"https://api-web.nhle.com/v1/gamecenter/2026020001/play-by-play",
                "actualCreditedGoalConceded":True,
            })
        areas[zone]={
            "officialConcededGoalEvents":events,
            # Deliberately contradictory shot metrics: G0 must ignore them.
            "shotsAgainst":1 if count else 999,
            "goalsAgainst":count,
            "leagueSavePctgPercentile":0.99 if count else 0.01,
        }
    data={
        "goalieId":goalie_id,
        "team":"TOR",
        "sourceClass":"INDEPENDENT_OFFICIAL_RINK_ORIGIN_PROXY",
        "samplePeerPopulationId":"stable-independent-pool",
        "samplePeerPopulationStable":True,
        "peerPopulationIndependentOfProjectedStarters":True,
        "peerSampleNeverLeagueEDGEPercentile":True,
        "historicalSampleAsOf":"2026-12-03",
        "sample":{"historicalGameIds":games},
        "observedAreas":areas,
        "weakZones":{},
    }
    return {
        "goalieId":goalie_id,
        "status":"EXPECTED",
        "sameCohortPbp":{
            "sourceUrl":"https://api-web.nhle.com/v1/gamecenter/2026020001/play-by-play",
            "data":data,
        },
    }


def directions(a,b):
    return (
        {"attacker":"FLA","defender":"TOR","targetGoalies":[a]},
        {"attacker":"TOR","defender":"FLA","targetGoalies":[b]},
    )


class G0GoalOnlyComparisonTests(unittest.TestCase):
    def test_more_credited_goal_concessions_wins_with_same_zones_and_sample_size(self):
        a,b=directions(profile("goalie-a",3),profile("goalie-b",1))
        result=compare_g0_shared_official_pbp(a,b)
        self.assertIsNotNone(result)
        self.assertEqual(result["attacker"],"FLA")
        proof=result["g0DecisionProof"]
        self.assertTrue(proof["actualCreditedGoalEventsOnly"])
        self.assertTrue(proof["shotCountsAndSavePercentilesNotUsed"])
        self.assertEqual(proof["goalieAHistoricalAppearances"],10)

    def test_shot_counts_and_percentiles_cannot_flip_g0(self):
        a1,b1=directions(profile("goalie-a",3),profile("goalie-b",1))
        a2,b2=directions(profile("goalie-a",3),profile("goalie-b",1))
        a2["targetGoalies"][0]["sameCohortPbp"]["data"]["observedAreas"]["LOW_SLOT"].update(
            {"shotsAgainst":9999,"leagueSavePctgPercentile":0.0})
        b2["targetGoalies"][0]["sameCohortPbp"]["data"]["observedAreas"]["LOW_SLOT"].update(
            {"shotsAgainst":1,"leagueSavePctgPercentile":1.0})
        self.assertEqual(compare_g0_shared_official_pbp(a1,b1)["attacker"],
                         compare_g0_shared_official_pbp(a2,b2)["attacker"])

    def test_equal_goal_counts_remain_unresolved(self):
        a,b=directions(profile("goalie-a",2),profile("goalie-b",2))
        self.assertIsNone(compare_g0_shared_official_pbp(a,b))

    def test_different_goal_zone_sets_do_not_block_goalie_selection(self):
        a,b=directions(
            profile("goalie-a",3,zones={"LOW_SLOT":3}),
            profile("goalie-b",1,zones={"HIGH_SLOT":1}),
        )
        result=compare_g0_shared_official_pbp(a,b)
        self.assertIsNotNone(result)
        self.assertEqual(result['attacker'],'FLA')

    def test_unequal_appearance_samples_are_compared_by_rate(self):
        a,b=directions(profile("goalie-a",3,sample_games=10),
                       profile("goalie-b",1,sample_games=9))
        result=compare_g0_shared_official_pbp(a,b)
        self.assertIsNotNone(result)
        self.assertEqual(result['attacker'],'FLA')

    def test_zero_concessions_is_a_valid_goalie_comparison(self):
        a,b=directions(profile('goalie-a',1),profile('goalie-b',0))
        result=compare_g0_shared_official_pbp(a,b)
        self.assertIsNotNone(result)
        self.assertEqual(result['attacker'],'FLA')

    def test_uncredited_event_is_excluded_but_other_credited_goals_still_count(self):
        a,b=directions(profile("goalie-a",3),profile("goalie-b",1))
        event=a["targetGoalies"][0]["sameCohortPbp"]["data"]["observedAreas"]["LOW_SLOT"]["officialConcededGoalEvents"][0]
        event["actualCreditedGoalConceded"]=False
        result=compare_g0_shared_official_pbp(a,b)
        self.assertIsNotNone(result)
        self.assertEqual(result["attacker"],"FLA")
        self.assertEqual(result["g0DecisionProof"]["goalieACreditedGoalsConceded"],2)

    def test_only_uncredited_events_cannot_select_a_side(self):
        a,b=directions(profile("goalie-a",3),profile("goalie-b",1))
        for direction in (a,b):
            events=direction["targetGoalies"][0]["sameCohortPbp"]["data"]["observedAreas"]["LOW_SLOT"]["officialConcededGoalEvents"]
            for event in events:
                event["actualCreditedGoalConceded"]=False
        self.assertIsNone(compare_g0_shared_official_pbp(a,b))

    def test_wrong_goalie_or_out_of_sample_event_cannot_select_a_side(self):
        a,b=directions(profile("goalie-a",3),profile("goalie-b",1))
        event=a["targetGoalies"][0]["sameCohortPbp"]["data"]["observedAreas"]["LOW_SLOT"]["officialConcededGoalEvents"][0]
        event["goalieId"]="different-goalie"
        self.assertIsNone(compare_g0_shared_official_pbp(a,b))


if __name__ == "__main__":
    unittest.main()
