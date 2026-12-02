import unittest

from runner.apps import merged, parse_devicectl, parse_ideviceinstaller


class Apps(unittest.TestCase):
    def test_devicectl_skips_xcuitest_helper(self):
        listing = {"result": {"apps": [{"name": "Notes+", "bundleIdentifier": "com.x.notes"},
                                       {"name": "WDA", "bundleIdentifier": "com.x.WebDriverAgentRunner.xctrunner"}]}}
        self.assertEqual(parse_devicectl(listing), [{"name": "Notes+", "bundle": "com.x.notes"}])

    def test_ideviceinstaller(self):
        text = 'CFBundleIdentifier, CFBundleVersion, CFBundleDisplayName\ncom.x.app, "440", "My App"\n'
        self.assertEqual(parse_ideviceinstaller(text), [{"name": "My App", "bundle": "com.x.app"}])

    def test_merged_lists_installed_first_then_apple(self):
        got = merged([{"name": "zeta", "bundle": "z"}, {"name": "Alpha", "bundle": "a"}])
        self.assertEqual([g["bundle"] for g in got[:2]], ["a", "z"])
        self.assertTrue(any(g["bundle"] == "com.apple.Preferences" and g["apple"] for g in got))


if __name__ == "__main__":
    unittest.main()
