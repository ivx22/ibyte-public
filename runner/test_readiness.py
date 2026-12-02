"""Unit tests for the readiness judgement."""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from runner.readiness import assign_ports, classify, parse_xcode_udids


class Classify(unittest.TestCase):
    def test_ready(self):
        verdict = classify({"name": "Phone", "ios": "27.0.1", "supported": True})
        self.assertEqual(verdict["status"], "ready")
        self.assertIsNone(verdict["blocker"])

    def test_unreadable_phone_is_not_paired(self):
        verdict = classify({"udid": "x", "name": "", "ios": "", "supported": False})
        self.assertEqual(verdict["status"], "blocked")
        self.assertIn("Not paired", verdict["blocker"])
        self.assertIn("Trust", verdict["fix"])

    def test_old_ios_is_blocked_with_the_version(self):
        verdict = classify({"name": "Old", "ios": "15.7", "supported": False})
        self.assertEqual(verdict["status"], "blocked")
        self.assertIn("15.7", verdict["blocker"])


class SlowFacts(unittest.TestCase):
    OK = {"name": "Phone", "ios": "16.3.1", "supported": True}

    def test_xcode_cannot_build_to_it(self):
        v = classify(dict(self.OK, xcode_supported=False, xcode="27.2"))
        self.assertEqual(v["status"], "blocked")
        self.assertIn("not supported by Xcode 27.2", v["blocker"])

    def test_expired_signing_blocks_with_resign(self):
        v = classify(dict(self.OK, signing={"status": "expired", "message": "XCUITest app signing expired on Mon"}))
        self.assertEqual((v["status"], v.get("resign")), ("blocked", True))
        self.assertIn("expired", v["blocker"])

    def test_valid_or_unknown_signing_is_ready(self):
        for status in ("ok", "warn", "missing", "unknown"):
            self.assertEqual(classify(dict(self.OK, signing={"status": status}))["status"], "ready")

    def test_parse_xcode_udids(self):
        listing = {"result": {"devices": [
            {"hardwareProperties": {"udid": "NEW"}, "connectionProperties": {"pairingState": "paired"}},
            {"hardwareProperties": {"udid": None, "ecid": 1}, "connectionProperties": {"pairingState": "unsupported"}},
        ]}}
        self.assertEqual(parse_xcode_udids(listing), {"NEW"})


class Ports(unittest.TestCase):
    def test_sequential_in_udid_order(self):
        self.assertEqual(assign_ports(["b", "a"]), {"a": 8100, "b": 8101})

    def test_pinned_port_wins_and_is_skipped(self):
        self.assertEqual(assign_ports(["a", "b", "c"], {"b": 8100}), {"a": 8101, "b": 8100, "c": 8102})


if __name__ == "__main__":
    unittest.main()
