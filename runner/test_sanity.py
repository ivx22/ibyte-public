import unittest

from runner.sanity import autolock_ok, autolock_row, autolock_value


def node(type_, text, bounds, value=None, children=None):
    return {"type": "XCUIElementTypeWindow" if type_ == "Window" else "XCUIElementType" + type_,
            "text": text, "desc": text, "value": value, "bounds": bounds,
            "visible": True, "children": children or []}


def screen(*rows):
    return node("Window", "", "0,0,414,896", children=list(rows))


class AutoLockValue(unittest.TestCase):
    def test_value_on_the_cell(self):
        tree = screen(node("Cell", "Auto-Lock", "0,300,414,344", value="Never"))
        self.assertEqual(autolock_value(tree), "Never")

    def test_value_in_a_static_text_beside_the_label(self):
        tree = screen(node("Cell", "", "0,300,414,344", children=[
            node("StaticText", "Auto‑Lock", "20,312,110,332"),
            node("StaticText", "30 seconds", "290,312,380,332"),
        ]))
        self.assertEqual(autolock_value(tree), "30 seconds")

    def test_text_on_another_row_is_ignored(self):
        tree = screen(node("StaticText", "Auto-Lock", "20,312,110,332"),
                      node("StaticText", "Raise to Wake", "20,360,150,380"),
                      node("StaticText", "On", "350,360,380,380"))
        self.assertIsNone(autolock_value(tree))

    def test_row_not_on_screen(self):
        self.assertIsNone(autolock_value(screen(node("StaticText", "Brightness", "20,100,120,120"))))


class AutoLockRow(unittest.TestCase):
    def test_picks_the_cell_over_its_label(self):
        tree = screen(node("Cell", "Auto-Lock", "0,300,414,344", children=[
            node("StaticText", "Auto-Lock", "20,312,110,332")]))
        self.assertEqual(autolock_row(tree)["bounds"], "0,300,414,344")

    def test_none_when_absent(self):
        self.assertIsNone(autolock_row(screen()))


class AutoLockOk(unittest.TestCase):
    def test_only_never_passes(self):
        self.assertTrue(autolock_ok("Never"))
        self.assertTrue(autolock_ok(" never "))
        for bad in ("30 seconds", "5 minutes", "", None):
            self.assertFalse(autolock_ok(bad), bad)


if __name__ == "__main__":
    unittest.main()
