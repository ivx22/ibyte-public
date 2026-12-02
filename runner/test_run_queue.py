import unittest

from runner.run_queue import next_runs, runs_ahead

Q = [{"run": "r1", "udid": "A"}, {"run": "r2", "udid": "A"}, {"run": "r3", "udid": "B"}]


class Next(unittest.TestCase):
    def test_oldest_per_idle_phone(self):
        self.assertEqual([i["run"] for i in next_runs(Q, set())], ["r1", "r3"])

    def test_busy_phone_waits(self):
        self.assertEqual([i["run"] for i in next_runs(Q, {"A"})], ["r3"])
        self.assertEqual(next_runs(Q, {"A", "B"}), [])

    def test_empty(self):
        self.assertEqual(next_runs([], set()), [])


class Ahead(unittest.TestCase):
    def test_counts_running_and_earlier_on_same_phone(self):
        self.assertEqual(runs_ahead(Q, "r2", {"A"}), 2)
        self.assertEqual(runs_ahead(Q, "r2", set()), 1)
        self.assertEqual(runs_ahead(Q, "r3", {"A"}), 0)

    def test_not_queued(self):
        self.assertIsNone(runs_ahead(Q, "nope", set()))


if __name__ == "__main__":
    unittest.main()
