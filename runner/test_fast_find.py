"""The native-query path, the canonical order, the tree cache and JPEG output."""

import base64
import io
import json
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from bridge.appium_backend import build_predicate            # noqa: E402
from bridge.ios_bridge import FAST_FIND_MAX, IOSBridge, canonical, full_type   # noqa: E402
from runner.test_wiring import FakeBackend                   # noqa: E402


def native(label, x, y, w=100, h=20, type_="XCUIElementTypeStaticText", name="", value=""):
    return {"type": type_, "name": name, "label": label, "value": value,
            "rect": {"x": x, "y": y, "width": w, "height": h}, "enabled": True, "visible": True}


class NativeBackend(FakeBackend):
    """A fake phone that also answers native queries, and counts tree reads."""

    def __init__(self, answers):
        super().__init__()
        self.answers = answers
        self.finds = 0
        self.sources = 0

    def find(self, name=None, text=None, label=None, exact=False, types=None):
        self.finds += 1
        if types:
            return self.answers.get("types", [])
        return self.answers.get(text or name or label, [])

    def source(self):
        self.sources += 1
        return super().source()


class Predicate(unittest.TestCase):
    def test_text_is_label_falling_back_to_value(self):
        self.assertEqual(
            build_predicate(text="Wi-Fi"),
            '(label CONTAINS[c] "Wi-Fi" OR ((label == nil OR label == "") '
            'AND value CONTAINS[c] "Wi-Fi"))')

    def test_exact_uses_equality(self):
        self.assertIn('label == "General"', build_predicate(text="General", exact=True))
        self.assertNotIn("CONTAINS", build_predicate(text="General", exact=True))

    def test_criteria_are_anded(self):
        built = build_predicate(name="cell", label="General")
        self.assertEqual(built, 'name CONTAINS[c] "cell" AND label CONTAINS[c] "General"')

    def test_quotes_and_backslashes_are_escaped(self):
        self.assertIn('\\"hi\\"', build_predicate(label='say "hi"'))
        self.assertIn("a\\\\b", build_predicate(label="a\\b"))

    def test_nothing_asked_builds_nothing(self):
        self.assertEqual(build_predicate(), "")
        self.assertEqual(build_predicate(text=""), "")


class Canonical(unittest.TestCase):
    def test_top_to_bottom_then_left_to_right(self):
        nodes = [{"bounds": "0,200,10,210", "text": "c"}, {"bounds": "50,100,60,110", "text": "b"},
                 {"bounds": "0,100,10,110", "text": "a"}]
        self.assertEqual([n["text"] for n in canonical(nodes)], ["a", "b", "c"])

    def test_container_comes_before_its_content(self):
        nodes = [{"bounds": "0,0,50,20", "text": "label"}, {"bounds": "0,0,400,50", "text": "cell"}]
        self.assertEqual([n["text"] for n in canonical(nodes)], ["cell", "label"])

    def test_exact_duplicates_collapse(self):
        node = {"bounds": "0,0,10,10", "text": "x", "type": "T", "id": "", "desc": "x"}
        self.assertEqual(len(canonical([dict(node), dict(node)])), 1)

    def test_type_spelling_is_unified(self):
        self.assertEqual(full_type("Switch"), "XCUIElementTypeSwitch")
        self.assertEqual(full_type("XCUIElementTypeSwitch"), "XCUIElementTypeSwitch")
        self.assertEqual(full_type(None), "")


class Booleans(unittest.TestCase):
    def test_the_tree_spells_true_three_ways(self):
        from bridge.ios_bridge import _truthy
        for yes in (True, "1", "true", "TRUE"):
            self.assertTrue(_truthy(yes))
        for no in (False, "0", "false", None, ""):
            self.assertFalse(_truthy(no))


class FastPath(unittest.TestCase):
    def test_a_native_answer_needs_no_tree_read(self):
        backend = NativeBackend({"General": [native("General", 16, 110)]})
        hits = json.loads(IOSBridge(backend).findNodes(None, "General", None, False))
        self.assertEqual(hits[0]["bounds"], "16,110,116,130")
        self.assertEqual(backend.sources, 0)

    def test_not_found_needs_no_tree_read(self):
        backend = NativeBackend({})
        self.assertEqual(json.loads(IOSBridge(backend).findNodes(None, "Nope", None, False)), [])
        self.assertEqual(backend.sources, 0)

    def test_native_results_come_back_in_canonical_order(self):
        backend = NativeBackend({"o": [native("lower", 0, 300), native("upper", 0, 100)]})
        hits = json.loads(IOSBridge(backend).findNodes(None, "o", None, False))
        self.assertEqual([h["text"] for h in hits], ["upper", "lower"])

    def test_too_many_matches_fall_back_to_the_tree_and_stay_there(self):
        many = [native("General %d" % i, 0, i * 10) for i in range(FAST_FIND_MAX + 1)]
        backend = NativeBackend({"General": many})
        bridge = IOSBridge(backend)
        hits = json.loads(bridge.findNodes(None, "General", None, False))
        self.assertEqual(len(hits), 1)              # the tree's answer, not the native one
        self.assertEqual(backend.sources, 1)
        bridge.click(1, 1)                          # drop the cached tree
        bridge.findNodes(None, "General", None, False)
        self.assertEqual(backend.finds, 1, "a query known to be broad skips the native path")

    def test_a_match_with_no_text_of_its_own_uses_the_tree(self):
        backend = NativeBackend({"general-cell": [native("", 0, 100, name="general-cell")]})
        hits = json.loads(IOSBridge(backend).findNodes("general-cell", None, None, True))
        self.assertEqual(backend.sources, 1)
        self.assertTrue(hits[0]["children"], "the tree answer carries children for get_text")

    def test_a_failing_native_query_falls_back_quietly(self):
        class Broken(NativeBackend):
            def find(self, **kwargs):
                raise RuntimeError("wda hiccup")
        hits = json.loads(IOSBridge(Broken({})).findNodes(None, "General", None, False))
        self.assertEqual(len(hits), 1)


class TreeCache(unittest.TestCase):
    def test_two_reads_in_a_row_cost_one_snapshot(self):
        backend = NativeBackend({})
        bridge = IOSBridge(backend)
        bridge.getRoot()
        bridge.dumpTree()
        self.assertEqual(backend.sources, 1)

    def test_any_action_drops_the_cache(self):
        for act in (lambda b: b.click(1, 1), lambda b: b.swipe(1, 1, 2, 2),
                    lambda b: b.inputText("x"), lambda b: b.launchApp("a.b"),
                    lambda b: b.pressHome()):
            backend = NativeBackend({})
            bridge = IOSBridge(backend)
            bridge.getRoot()
            act(bridge)
            bridge.getRoot()
            self.assertEqual(backend.sources, 2)


class Scrolling(unittest.TestCase):
    def test_scroll_stays_inside_the_scrollable_found_natively(self):
        table = native("", 0, 96, 390, 748, type_="XCUIElementTypeTable")
        backend = NativeBackend({"types": [table]})
        self.assertTrue(IOSBridge(backend).scroll("down"))
        x1, y1, x2, y2 = backend.swipes[0]
        self.assertTrue(96 < y2 < y1 < 844)
        self.assertEqual(backend.sources, 0)


    def test_the_largest_scrollable_wins_even_when_marked_hidden(self):
        chips = native("", 12, 120, 390, 40, type_="XCUIElementTypeScrollView")
        lessons = dict(native("", 0, 0, 390, 844, type_="XCUIElementTypeCollectionView"),
                       visible=False)
        backend = NativeBackend({"types": [chips, lessons]})
        self.assertTrue(IOSBridge(backend).scroll("down"))
        x1, y1, x2, y2 = backend.swipes[0]
        self.assertGreater(y1 - y2, 300, "a real scroll through the lesson list")

    def test_a_scroll_too_short_to_be_a_scroll_is_refused(self):
        chips = native("", 12, 120, 390, 40, type_="XCUIElementTypeScrollView")
        backend = NativeBackend({"types": [chips]})
        self.assertFalse(IOSBridge(backend).scroll("down"))
        self.assertEqual(backend.swipes, [], "nothing may touch the screen")


class Jpeg(unittest.TestCase):
    def test_screenshot_is_converted_to_jpeg(self):
        from PIL import Image
        png = io.BytesIO()
        Image.new("RGB", (8, 16), (200, 10, 10)).save(png, "PNG")

        class Shot(FakeBackend):
            def screenshot(self):
                return png.getvalue()
        raw = base64.b64decode(IOSBridge(Shot()).takeScreenshot())
        self.assertEqual(raw[:3], b"\xff\xd8\xff")
        self.assertEqual(Image.open(io.BytesIO(raw)).size, (8, 16))


if __name__ == "__main__":
    unittest.main()
