"""End-to-end wiring test with a fake phone."""

import json
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "core"))

from bridge.backend import Backend          # noqa: E402
from bridge.ios_bridge import IOSBridge     # noqa: E402


def node(type_, label="", name="", value=None, x=0, y=0, w=0, h=0, children=()):
    return {"type": type_, "label": label, "name": name, "value": value,
            "rect": {"x": x, "y": y, "width": w, "height": h},
            "isEnabled": "true", "isVisible": "true", "children": list(children)}


SOURCE = node("XCUIElementTypeApplication", label="Settings", w=390, h=844, children=[
    node("XCUIElementTypeWindow", w=390, h=844, children=[
        node("XCUIElementTypeNavigationBar", label="Settings", w=390, h=96, children=[
            node("XCUIElementTypeStaticText", label="Settings", x=20, y=50, w=120, h=40),
        ]),
        node("XCUIElementTypeTable", name="settings-table", y=96, w=390, h=748, children=[
            node("XCUIElementTypeCell", name="general-cell", y=100, w=390, h=44, children=[
                node("XCUIElementTypeStaticText", label="General", x=16, y=110, w=100, h=24),
            ]),
            node("XCUIElementTypeCell", name="privacy-cell", y=150, w=390, h=44, children=[
                node("XCUIElementTypeStaticText", label="Privacy & Security",
                     x=16, y=160, w=200, h=24),
            ]),
            node("XCUIElementTypeCell", name="wifi-cell", y=200, w=390, h=44, children=[
                node("XCUIElementTypeStaticText", label="Wi-Fi", x=16, y=210, w=60, h=24),
                node("XCUIElementTypeStaticText", label="", value="Not Connected",
                     x=250, y=210, w=120, h=24),
            ]),
        ]),
    ]),
])

PNG_1X1 = (b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x04\x00\x00\x00\x08\xa0"
           b"\x08\x06\x00\x00\x00\x00\x00\x00\x00")


class FakeBackend(Backend):
    def __init__(self):
        self.taps = []
        self.swipes = []
        self.typed = []
        self.activated = []
        self.home_presses = 0

    def tap(self, x, y): self.taps.append((x, y))
    def double_tap(self, x, y): self.taps.append(("double", x, y))
    def long_press(self, x, y, duration_ms=1000): self.taps.append(("long", x, y))
    def swipe(self, x1, y1, x2, y2, duration_ms=300, hold_ms=0): self.swipes.append((x1, y1, x2, y2))
    def type_text(self, text, clear_first=False): self.typed.append((text, clear_first))
    def source(self): return SOURCE
    def screenshot(self): return PNG_1X1
    def window_size(self): return (390, 844)
    def orientation(self): return "PORTRAIT"
    def set_orientation(self, value): pass
    def activate_app(self, bundle_id): self.activated.append(bundle_id)
    def terminate_app(self, bundle_id): pass
    def active_app(self): return "com.apple.Preferences"
    def press_home(self): self.home_presses += 1
    def device_info(self): return {"udid": "fake", "window_points": (390, 844)}
    def quit(self): pass


class BridgeShape(unittest.TestCase):
    def setUp(self):
        self.backend = FakeBackend()
        self.bridge = IOSBridge(self.backend)

    def test_getRoot_is_a_json_string_in_far_auto_shape(self):
        root = json.loads(self.bridge.getRoot())
        self.assertEqual(root["bounds"], "0,0,390,844")
        for key in ("bounds", "text", "desc", "children"):
            self.assertIn(key, root)

    def test_dumpTree_is_rooted_at_root(self):
        self.assertIn("root", json.loads(self.bridge.dumpTree()))

    def test_text_falls_back_to_value(self):
        hits = json.loads(self.bridge.findNodes(None, "Not Connected", None, False))
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0]["text"], "Not Connected")

    def test_findNodes_substring_is_case_insensitive(self):
        self.assertTrue(json.loads(self.bridge.findNodes(None, "privacy", None, False)))

    def test_findNodes_exact_requires_full_match(self):
        self.assertFalse(json.loads(self.bridge.findNodes(None, "privacy", None, True)))
        self.assertTrue(json.loads(self.bridge.findNodes(None, "Privacy & Security", None, True)))

    def test_findNodes_by_accessibility_identifier(self):
        hits = json.loads(self.bridge.findNodes("general-cell", None, None, True))
        self.assertEqual(len(hits), 1)

    def test_criteria_are_anded(self):
        self.assertFalse(json.loads(self.bridge.findNodes("wifi-cell", "General", None, False)))

    def test_getScreenSize_is_a_w_h_string(self):
        self.assertEqual(self.bridge.getScreenSize(), "390,844")

    def test_getNodeByPath(self):
        found = json.loads(self.bridge.getNodeByPath("root/0/1/0"))
        self.assertEqual(found["id"], "general-cell")

    def test_unimplemented_methods_return_none_and_do_not_raise(self):
        self.assertIsNone(self.bridge.getLastToast())
        self.assertIsNone(self.bridge.recentSms("x"))

    def test_backend_failure_becomes_false_not_an_exception(self):
        class Broken(FakeBackend):
            def tap(self, x, y): raise RuntimeError("device gone")
        self.assertFalse(IOSBridge(Broken()).click(10, 10))


class ThroughAutomator(unittest.TestCase):
    """The same calls the spike script makes, driven against the fake phone."""

    def setUp(self):
        import automator
        import testkit
        self.automator = automator
        self.testkit = testkit
        self.backend = FakeBackend()
        self.tmp = tempfile.mkdtemp()
        automator.bridge = IOSBridge(self.backend)
        automator.report = self
        automator.files_dir = self.tmp
        automator.scripts_dir = self.tmp
        automator.run_name = "wiring"
        automator.current_session = 1
        self.cases = []
        testkit._begin(1, "wiring")

    # stands in for RunReport
    def recordCase(self, case_json): self.cases.append(json.loads(case_json))
    def saveArtifact(self, script, name, data): return name

    def test_get_all_text_walks_the_tree_in_order(self):
        texts = self.automator.get_all_text()
        self.assertEqual(texts[:3], ["Settings", "General", "Privacy & Security"])

    def test_click_text_taps_the_centre_of_the_match(self):
        self.assertTrue(self.automator.click_text("General"))
        self.assertEqual(self.backend.taps, [(66.0, 122.0)])

    def test_wait_for_element_settles_and_returns_bounds(self):
        found = self.automator.wait_for_element(text="Wi-Fi", timeout_ms=2000)
        self.assertEqual(found["bounds"], "16,210,76,234")

    def test_scroll_swipes_inside_the_scrollable(self):
        self.assertTrue(self.automator.scroll("down"))
        x1, y1, x2, y2 = self.backend.swipes[0]
        self.assertTrue(96 <= y2 < y1 <= 844, "swipe stays inside the table")

    def test_launch_app_and_foreground_check(self):
        self.assertTrue(self.automator.launch_app("com.apple.Preferences"))
        self.assertEqual(self.backend.activated, ["com.apple.Preferences"])
        self.assertEqual(self.automator.get_current_package(), "com.apple.Preferences")

    def test_a_failing_case_is_recorded_not_raised(self):
        with self.automator.test_case("W-1", "a failing case"):
            self.automator.require(self.automator.click_text("NoSuchRow"), "tapped a missing row")
        self.testkit._end()
        self.assertEqual(self.cases[0]["outcome"], "failed")

    def test_a_passing_case_is_recorded(self):
        with self.automator.test_case("W-2", "a passing case"):
            self.automator.require(self.automator.click_text("General"), "tapped General")
        self.testkit._end()
        self.assertEqual(self.cases[0]["outcome"], "passed")

    def test_unsupported_api_returns_falsy_and_never_raises(self):
        self.assertFalse(self.automator.get_last_toast())


class ResultFile(unittest.TestCase):
    def test_result_json_has_totals_and_cases(self):
        from runner.run import RunReport
        import runner.run as run_module
        tmp = tempfile.mkdtemp()
        run_module.FILES_DIR = os.path.join(tmp, "files")
        run_module.RESULTS_DIR = os.path.join(tmp, "results")
        report = RunReport("wiring_test", "wiring", {"udid": "fake", "ios": "17.0"})
        report.recordCase(json.dumps({"id": "A", "outcome": "passed"}))
        report.recordCase(json.dumps({"id": "B", "outcome": "failed"}))
        path = report.write("failed")
        with open(path) as handle:
            written = json.load(handle)
        self.assertEqual(written["totals"], {"cases": 2, "passed": 1, "failed": 1,
                                             "errored": 0, "skipped": 0})
        self.assertEqual(written["status"], "failed")
        self.assertEqual(len(written["cases"]), 2)

    def test_saveArtifact_writes_a_real_file(self):
        from runner.run import RunReport
        import base64
        import runner.run as run_module
        tmp = tempfile.mkdtemp()
        run_module.FILES_DIR = os.path.join(tmp, "files")
        run_module.RESULTS_DIR = os.path.join(tmp, "results")
        report = RunReport("wiring_art", "wiring", {})
        stored = report.saveArtifact("wiring", "001_shot.jpg",
                                     base64.b64encode(PNG_1X1).decode("ascii"))
        self.assertTrue(stored)
        self.assertTrue(os.path.isfile(os.path.join(report.files_dir, "001_shot.jpg")))


if __name__ == "__main__":
    unittest.main()
