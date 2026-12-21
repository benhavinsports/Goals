import unittest
from unrestricted.g9_approaches import families, tally


class GateNineTests(unittest.TestCase):
    def setUp(self):
        self.pool = {str(i): {str(10+i): ({1}, False)} for i in range(3)}
        self.groups = [[(1, 1)]] * 5

    def test_manifest(self):
        rules = families()
        self.assertEqual([len(g) for g in rules], [7200, 5540, 4016, 256, 148])
        self.assertEqual(len(set().union(*rules)), 17160)
        for group in rules:
            self.assertTrue(all(0 < t <= m.bit_count() and m < 2**20 for m, t in group))

    def test_three_votes_required(self):
        groups = self.groups[:3] + [[(2, 1)]] * 2
        self.assertEqual(tally(self.pool, groups)["approved"],
                         (("0", "10"), ("1", "11"), ("2", "12")))
        groups[2] = [(2, 1)]
        self.assertFalse(tally(self.pool, groups)["approved"])

    def test_no_oversized_fill_or_duplicate_identity(self):
        self.pool["3"] = {"13": ({1}, False)}
        self.assertFalse(tally(self.pool, self.groups)["approved"])
        del self.pool["3"]
        self.pool["2"] = {"10": ({1}, False)}
        self.assertFalse(tally(self.pool, self.groups)["approved"])

    def test_no_combining_different_routes(self):
        self.pool["0"] = {"10": ({1, 2}, False)}
        for i in ("1", "2"):
            self.pool[i] = {str(10 + int(i)): ({3}, False)}
        self.assertFalse(tally(self.pool, [[(3, 2)]] * 5)["approved"])

    def test_tied_trios_abstain(self):
        self.pool["0"]["15"] = ({2}, False)
        for i in ("1", "2"):
            self.pool[i] = {str(10 + int(i)): ({3}, False)}
        result = tally(self.pool, [[(1, 1), (2, 1)]] * 5)
        self.assertTrue(all(not g["vote"] and g["complete"] == 2 for g in result["groups"]))

    def test_diagnostic_cannot_change_original(self):
        self.pool["0"]["15"] = ({1}, True)
        self.assertTrue(tally(self.pool, self.groups, diagnostic=True)["approved"])
        self.assertFalse(tally(self.pool, self.groups)["approved"])
