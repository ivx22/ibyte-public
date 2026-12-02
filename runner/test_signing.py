import unittest
from datetime import datetime, timedelta, timezone

from runner.devices import friendly_model
from runner.signing import classify_signing, profile_covers, runner_bundle, xcode_failure_hint

NOW = datetime(2026, 12, 1, 6, 0, tzinfo=timezone.utc)
B = "com.example.WebDriverAgentRunner.xctrunner"


def prof(team, app_id, days):
    return {"team": team, "app_id": app_id, "expires": NOW + timedelta(days=days)}


class Covers(unittest.TestCase):
    def test_exact_and_wildcard(self):
        self.assertTrue(profile_covers("TEAM1." + B, "TEAM1", B))
        self.assertTrue(profile_covers("TEAM1.*", "TEAM1", B))
        self.assertFalse(profile_covers("TEAM2." + B, "TEAM1", B))
        self.assertFalse(profile_covers("TEAM1.com.other.app", "TEAM1", B))

    def test_runner_bundle(self):
        self.assertEqual(runner_bundle("com.x.WDA"), "com.x.WDA.xctrunner")
        self.assertEqual(runner_bundle("com.x.WDA.xctrunner"), "com.x.WDA.xctrunner")


class Classify(unittest.TestCase):
    def go(self, profiles, installed=True, team="TEAM1"):
        return classify_signing(installed, profiles, team, B, NOW)

    def test_valid(self):
        r = self.go([prof("TEAM1", "TEAM1." + B, 6)])
        self.assertEqual((r["status"], r["ok"]), ("ok", True))
        self.assertIn("6 days left", r["message"])

    def test_newest_profile_wins(self):
        r = self.go([prof("TEAM1", "TEAM1." + B, -3), prof("TEAM1", "TEAM1." + B, 5)])
        self.assertEqual(r["status"], "ok")

    def test_expiring_soon_warns_but_runs(self):
        r = self.go([prof("TEAM1", "TEAM1." + B, 0.25)])
        self.assertEqual((r["status"], r["ok"]), ("warn", True))
        self.assertIn("6 hours", r["message"])

    def test_expired_stops(self):
        r = self.go([prof("TEAM1", "TEAM1." + B, -1)])
        self.assertEqual((r["status"], r["ok"]), ("expired", False))

    def test_other_team_stops(self):
        r = self.go([prof("TEAM9", "TEAM9." + B, 5)])
        self.assertEqual((r["status"], r["ok"]), ("wrong_team", False))
        self.assertIn("TEAM9", r["message"])

    def test_not_installed_is_fine(self):
        self.assertEqual(self.go([], installed=False)["status"], "missing")

    def test_unreadable_carries_on(self):
        r = self.go([], installed=None)
        self.assertEqual((r["status"], r["ok"]), ("unknown", True))


class Hints(unittest.TestCase):
    def test_known_failures(self):
        self.assertIn("Trust", xcode_failure_hint("Developer App Certificate is not trusted."))
        self.assertIn("locked", xcode_failure_hint("could not be, unlocked"))
        self.assertIsNone(xcode_failure_hint("something new"))


class ModelNames(unittest.TestCase):
    def test_friendly_names(self):
        names = {"iPhone17,3": "iPhone 16"}
        self.assertEqual(friendly_model("iPhone17,3", names), "iPhone 16")
        self.assertEqual(friendly_model("iPhone99,1", names, "iPhone 30"), "iPhone 30")
        self.assertEqual(friendly_model("iPhone99,1", names), "iPhone99,1")


if __name__ == "__main__":
    unittest.main()
