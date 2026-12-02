import unittest

from runner.inspect_snippets import (action_line, annotate, center, flatten, node_at,
                                     node_at_point, script_from, suggest, tap_line)


def n(text="", id="", desc="", bounds="0,0,10,10", children=(), visible=True):
    return {"text": text, "id": id, "desc": desc, "bounds": bounds, "children": list(children),
            "type": "XCUIElementTypeOther", "visible": visible}


TREE = n(children=[
    n("Settings", id="Settings", bounds="0,0,100,40"),
    n(children=[n("Wi-Fi", bounds="0,50,100,90"), n("On", bounds="0,50,100,90"), n("On", bounds="0,100,100,140")]),
    n(id="playerView", bounds="0,200,390,420"),
])


class Paths(unittest.TestCase):
    def test_flatten_order_and_paths(self):
        self.assertEqual([p for p, _ in flatten(TREE)], ["", "0", "1", "1/0", "1/1", "1/2", "2"])

    def test_node_at_accepts_root_prefix(self):
        self.assertEqual(node_at(TREE, "root/1/2")["bounds"], "0,100,100,140")
        self.assertIsNone(node_at(TREE, "9"))

    def test_center(self):
        self.assertEqual(center("0,50,100,90"), (50, 70))
        self.assertIsNone(center("bad"))


class Suggest(unittest.TestCase):
    def codes(self, path):
        return [s["code"] for s in suggest(TREE, path)]

    def test_unique_id_first(self):
        got = suggest(TREE, "0")
        self.assertEqual(got[0]["code"], 'a.click_id("Settings", exact=True)')
        self.assertTrue(got[0]["stable"])
        self.assertIn('a.click_text("Settings", exact=True)', self.codes("0"))

    def test_unique_text(self):
        self.assertEqual(self.codes("1/0")[0], 'a.click_text("Wi-Fi", exact=True)')

    def test_repeated_text_gets_index(self):
        got = suggest(TREE, "1/2")[0]
        self.assertEqual(got["code"], 'a.click_element(a.find_elements(text="On", exact=True)[1])')
        self.assertFalse(got["stable"])
        self.assertIn("2nd", got["note"])

    def test_blank_container_falls_back_to_path_and_point(self):
        got = self.codes("2")
        self.assertEqual(got[0], 'a.click_id("playerView", exact=True)')
        self.assertIn('a.click_element(a.find_by_path("root/2"))', got)
        self.assertIn("a.click(195, 310)", got)

    def test_quotes_are_escaped(self):
        tree = n(children=[n('Say "hi"')])
        self.assertEqual(suggest(tree, "0")[0]["code"], 'a.click_text("Say \\"hi\\"", exact=True)')

    def test_hidden_node_is_flagged(self):
        tree = n(children=[n("Later", visible=False)])
        self.assertIn("Not visible", suggest(tree, "0")[0]["note"])

    def test_annotate(self):
        tree = annotate(n(children=[n("A")]))
        self.assertEqual(tree["children"][0]["path"], "0")
        self.assertTrue(tree["children"][0]["snippets"])


class Recorder(unittest.TestCase):
    def test_smallest_element_under_point(self):
        self.assertEqual(node_at_point(TREE, 50, 70)[0], "1/0")      # Wi-Fi and On overlap; Wi-Fi is first
        self.assertEqual(node_at_point(TREE, 300, 300)[0], "2")
        self.assertEqual(node_at_point(TREE, 9999, 9999), None)

    def test_tap_records_stable_selector_with_wait(self):
        self.assertEqual(tap_line(TREE, 50, 20), 'a.click_id("Settings", exact=True, timeout_ms=5000)')
        self.assertEqual(tap_line(TREE, 50, 70), 'a.click_text("Wi-Fi", exact=True, timeout_ms=5000)')

    def test_tap_on_repeated_text_records_index(self):
        self.assertTrue(tap_line(TREE, 50, 120).startswith('a.click_element(a.find_elements(text="On", exact=True)[1])'))

    def test_tap_on_nothing_records_point(self):
        self.assertEqual(tap_line(None, 10, 20), "a.click(10, 20)")

    def test_tap_without_wait(self):
        self.assertEqual(tap_line(TREE, 50, 70, wait_ms=0), 'a.click_text("Wi-Fi", exact=True)')

    def test_other_actions(self):
        self.assertEqual(action_line("scroll", {"direction": "up"}), 'a.scroll("up")')
        self.assertEqual(action_line("launch", {"bundle": "com.x"}), 'a.launch_app("com.x")')
        self.assertIsNone(action_line("lock", {}))

    def test_script_wraps_lines(self):
        src = script_from(['a.press_home()'])
        self.assertIn('with a.test_case("REC-1", "Recorded flow"):', src)
        self.assertIn("        a.press_home()", src)
        compile(src, "rec.py", "exec")


if __name__ == "__main__":
    unittest.main()
