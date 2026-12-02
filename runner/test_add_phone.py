import unittest

from runner.add_phone import assess, next_port, parse_devmode

READY = {"paired": True, "pairing": "paired", "usb_trusted": True, "ios": "26.5", "devmode": "enabled", "ddi": True}


class Assess(unittest.TestCase):
    def test_all_done(self):
        self.assertTrue(all(done for done, _ in assess(True, READY).values()))

    def test_not_on_cable_blocks_the_rest(self):
        got = assess(False, None)
        self.assertEqual(got["usb"][0], False)
        self.assertIn("waiting for: Plugged in", got["paired"][1])

    def test_not_trusted(self):
        got = assess(True, dict(READY, paired=False, pairing="unpaired"))
        self.assertEqual((got["usb"][0], got["paired"][0]), (True, False))
        self.assertIn("unpaired", got["paired"][1])

    def test_xcode_paired_but_usb_not_trusted(self):
        got = assess(True, dict(READY, usb_trusted=False))
        self.assertFalse(got["paired"][0])
        self.assertIn("not trusted", got["paired"][1])

    def test_usb_check_unavailable_falls_back_to_xcode(self):
        self.assertTrue(assess(True, dict(READY, usb_trusted=None))["paired"][0])

    def test_xcode_dropped_this_ios(self):
        got = assess(True, dict(READY, ios="16.3.1", xcode_sees=False, xcode="27.2"))
        self.assertFalse(got["ios"][0])
        self.assertIn("not supported by Xcode 27.2", got["ios"][1])
        self.assertIn("waiting for", got["devmode"][1])

    def test_old_ios(self):
        self.assertFalse(assess(True, dict(READY, ios="15.7"))["ios"][0])

    def test_developer_mode_off(self):
        got = assess(True, dict(READY, devmode="disabled"))
        self.assertEqual((got["ios"][0], got["devmode"][0]), (True, False))
        self.assertIn("waiting for", got["ddi"][1])


class DevMode(unittest.TestCase):
    def test_reads_this_phone_only(self):
        listing = "Device                 DeveloperMode\nAAA                    enabled\nBBB  disabled\n"
        self.assertEqual(parse_devmode(listing, "BBB"), "disabled")
        self.assertEqual(parse_devmode(listing, "AAA"), "enabled")
        self.assertIsNone(parse_devmode(listing, "CCC"))
        self.assertIsNone(parse_devmode(None, "AAA"))


class Ports(unittest.TestCase):
    def test_lowest_free(self):
        self.assertEqual(next_port({}, set()), 8100)
        self.assertEqual(next_port({"a": {"wda_port": 8100}}, {8101}), 8102)

    def test_skips_port_of_a_phone_already_on_the_dashboard(self):
        self.assertEqual(next_port({}, {8100}), 8101)


if __name__ == "__main__":
    unittest.main()
