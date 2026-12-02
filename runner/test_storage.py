import unittest

from runner.storage import DAY_MS, old_runs

NOW = 100 * DAY_MS


class Old(unittest.TestCase):
    def test_only_older_than_cutoff_and_not_kept(self):
        recs = [{"run": "a", "started_at": NOW - 40 * DAY_MS}, {"run": "b", "started_at": NOW - 5 * DAY_MS},
                {"run": "c", "started_at": NOW - 90 * DAY_MS}, {"run": "d"}]
        self.assertEqual(old_runs(recs, NOW, 30, {"c"}), ["a"])


if __name__ == "__main__":
    unittest.main()
