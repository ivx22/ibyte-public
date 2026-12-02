"""Unit tests for the pure device logic."""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from runner.devices import is_supported, parse_version, wda_family


class ParseVersion(unittest.TestCase):
    def test_full(self):
        self.assertEqual(parse_version("16.3.1"), (16, 3, 1))

    def test_two_part(self):
        self.assertEqual(parse_version("27.0"), (27, 0))

    def test_junk_is_dropped_not_guessed(self):
        self.assertEqual(parse_version("17.0 beta"), (17,))
        self.assertEqual(parse_version(""), ())
        self.assertEqual(parse_version(None), ())


class Supported(unittest.TestCase):
    def test_floor(self):
        self.assertTrue(is_supported("16.0"))
        self.assertFalse(is_supported("15.7.9"))

    def test_future_versions_are_supported(self):
        self.assertTrue(is_supported("27.0.1"))

    def test_unknown_is_not_supported(self):
        self.assertFalse(is_supported(""))


class WdaFamily(unittest.TestCase):
    def test_split(self):
        self.assertEqual(wda_family("16.3.1"), "legacy")
        self.assertEqual(wda_family("17.0"), "modern")
        self.assertEqual(wda_family("27.0.1"), "modern")

    def test_unknown(self):
        self.assertEqual(wda_family("nonsense"), "unknown")


if __name__ == "__main__":
    unittest.main()
