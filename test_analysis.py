import unittest
from analysis import reconcile, summarize


class Checks(unittest.TestCase):
    def test_snapshot(self):
        rows = summarize()
        self.assertEqual(sum(row[1] for row in rows), 1623)
        self.assertEqual(dict((r[0], r[1]) for r in rows)["GOAL"], 308)

    def test_exclude_shootout(self):
        sample = {"team_codes": ["A", "B"], "match": {"home_score": 1, "away_score": 1},
                  "events": [{"event_type": "GOAL", "team_code": "A"},
                             {"event_type": "GOAL", "team_code": "B"},
                             {"event_type": "SHOOTOUT", "team_code": "B"}]}
        self.assertEqual(reconcile(sample), {"A": 1, "B": 1})
        sample["events"].pop(0)
        with self.assertRaises(ValueError):
            reconcile(sample)


if __name__ == "__main__":
    unittest.main()
