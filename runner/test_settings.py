import unittest

from runner.settings import DEFAULTS, validate


class Validate(unittest.TestCase):
    def test_good_values_pass(self):
        clean, errors = validate({"autolock_check": False, "phone_wait_min": "3", "screenshots": "off",
                                  "appium_url": "http://127.0.0.1:4723/", "team_id": "ABCDE12345",
                                  "wda_bundle_id": "com.me.WebDriverAgentRunner"})
        self.assertEqual(errors, {})
        self.assertEqual(clean["phone_wait_min"], 3)
        self.assertEqual(clean["appium_url"], "http://127.0.0.1:4723")

    def test_out_of_range_and_wrong_types(self):
        _, errors = validate({"phone_wait_min": 99, "autolock_check": "yes", "screenshots": "some",
                              "appium_url": "localhost", "team_id": "short", "recorder_wait_sec": "x"})
        self.assertEqual(set(errors), {"phone_wait_min", "autolock_check", "screenshots", "appium_url",
                                       "team_id", "recorder_wait_sec"})
        self.assertIn("between 1 and 15", errors["phone_wait_min"])

    def test_empty_signing_is_allowed(self):
        self.assertEqual(validate({"team_id": "", "wda_bundle_id": ""}), ({"team_id": "", "wda_bundle_id": ""}, {}))

    def test_unknown_keys_dropped(self):
        self.assertEqual(validate({"nope": 1}), ({}, {}))

    def test_defaults_are_valid(self):
        self.assertEqual(validate(DEFAULTS)[1], {})


if __name__ == "__main__":
    unittest.main()
