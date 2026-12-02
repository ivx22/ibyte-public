"""Inspector: which script line finds this element?"""

from __future__ import annotations

import json


def flatten(tree: dict | None) -> list[tuple[str, dict]]:
    """[(path, node)] in tree order."""
    out, stack = [], [("", tree)] if tree else []
    while stack:
        path, node = stack.pop()
        out.append((path, node))
        kids = node.get("children") or []
        for i in range(len(kids) - 1, -1, -1):
            stack.append(("%s/%d" % (path, i) if path else str(i), kids[i]))
    return out


def node_at(tree: dict | None, path: str) -> dict | None:
    node = tree
    for part in [p for p in (path or "").split("/") if p and p != "root"]:
        try:
            node = (node.get("children") or [])[int(part)]
        except (ValueError, IndexError, AttributeError):
            return None
    return node


def center(bounds: str) -> tuple[int, int] | None:
    try:
        l, t, r, b = (int(float(v)) for v in str(bounds).split(","))
    except ValueError:
        return None
    return (l + r) // 2, (t + b) // 2


def _q(value: str) -> str:
    return json.dumps(value, ensure_ascii=False)


def _ordinal(n: int) -> str:
    return "%d%s" % (n, "th" if 10 <= n % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th"))


def suggest(tree: dict | None, path: str) -> list[dict]:
    """Snippets for the node at path: [{"label", "code", "note", "stable"}], best first."""
    node = node_at(tree, path)
    if node is None:
        return []
    nodes = [n for _, n in flatten(tree)]
    out = []

    def by(key: str, arg: str, label: str, one_line, many_note: str):
        value = node.get(key) or ""
        if not value:
            return
        same = [n for n in nodes if (n.get(key) or "") == value]
        if len(same) == 1:
            out.append({"label": label, "code": one_line(_q(value)), "stable": True,
                        "note": many_note})
        else:
            i = next(k for k, n in enumerate(same) if n is node)
            out.append({"label": "%s, %s match" % (label, _ordinal(i + 1)),
                        "code": "a.click_element(a.find_elements(%s=%s, exact=True)[%d])" % (arg, _q(value), i),
                        "stable": False,
                        "note": "%d elements on this screen share this %s; this is the %s. Breaks if "
                                "their order changes." % (len(same), "id" if key == "id" else key, _ordinal(i + 1))})

    by("id", "resource_id", "Tap by id", lambda v: "a.click_id(%s, exact=True)" % v,
       "Unique accessibility id: the most stable choice.")
    if (node.get("text") or "") != (node.get("id") or ""):
        by("text", "text", "Tap by text", lambda v: "a.click_text(%s, exact=True)" % v,
           "Unique text on this screen. Breaks if the wording or language changes.")
    elif node.get("text"):
        out.append({"label": "Tap by text", "code": "a.click_text(%s, exact=True)" % _q(node["text"]),
                    "stable": True, "note": "Same as the id here; either works."})
    if node.get("desc") and node.get("desc") not in (node.get("text"), node.get("id")):
        by("desc", "desc", "Find by description",
           lambda v: "a.click_element(a.find_elements(desc=%s, exact=True)[0])" % v,
           "Unique accessibility label.")

    text = node.get("text") or ""
    if text:
        out.append({"label": "Check it is shown", "stable": True,
                    "code": "a.require(a.wait_for_text(%s, exact=True, timeout_ms=5000), %s)"
                            % (_q(text), _q("%s is shown" % text)),
                    "note": "Waits up to 5 s, then fails the case with this message."})

    out.append({"label": "By tree path", "stable": False,
                "code": "a.click_element(a.find_by_path(%s))" % _q("root/" + path if path else "root"),
                "note": "Position in the tree. Breaks when anything above it on the screen changes."})
    point = center(node.get("bounds", ""))
    if point:
        out.append({"label": "Tap the point", "stable": False, "code": "a.click(%d, %d)" % point,
                    "note": "Centre of the element in points. Last resort: breaks on another "
                            "phone size or layout."})
    if not node.get("visible", True):
        for item in out:
            item["note"] += " Not visible on screen right now (scrolled away or covered)."
    return out


def annotate(tree: dict | None) -> dict | None:
    """The tree with "path" and "snippets" on every node, for the inspector page."""
    for path, node in flatten(tree):
        node["path"] = path
    for path, node in flatten(tree):
        node["snippets"] = suggest(tree, path)
    return tree


# ---------------- recorder: one script line per action ----------------

WAIT_MS = 5000


def _area(bounds: str):
    try:
        l, t, r, b = (int(float(v)) for v in str(bounds).split(","))
    except ValueError:
        return None
    return l, t, r, b


def node_at_point(tree: dict | None, x: float, y: float) -> tuple[str, dict] | None:
    """The smallest visible element under the point, as (path, node)."""
    best, best_area = None, None
    for path, node in flatten(tree):
        box = _area(node.get("bounds", ""))
        if not box or node.get("visible") is False:
            continue
        l, t, r, b = box
        if r <= l or b <= t or not (l <= x <= r and t <= y <= b):
            continue
        area = (r - l) * (b - t)
        named = bool(node.get("text") or node.get("id"))
        if best is None or area < best_area or (area == best_area and named and
                                                 not (best[1].get("text") or best[1].get("id"))):
            best, best_area = (path, node), area
    return best


def tap_line(tree: dict | None, x: float, y: float, wait_ms: int = WAIT_MS) -> str:
    """The script line that repeats a tap at (x, y): the element's most stable selector, waiting up to wait_ms for it (0: no wait); the raw point only when nothing better exists."""
    found = node_at_point(tree, x, y)
    if found:
        path, node = found
        name = node.get("text") or node.get("id") or ""
        for snip in suggest(tree, path):
            code = snip["code"]
            if code.startswith(("a.click_id(", "a.click_text(")):
                return code[:-1] + (", timeout_ms=%d)" % wait_ms if wait_ms else ")")
            if code.startswith("a.click_element(a.find_elements("):
                return code + "  # %s" % (snip["note"].split(";")[0])
        if name:
            return "a.click(%d, %d)  # %s" % (x, y, name)
    return "a.click(%d, %d)" % (x, y)


def action_line(action: str, body: dict) -> str | None:
    """Lines for the actions that are not taps."""
    if action == "scroll":
        return "a.scroll(%s)" % _q(body.get("direction", "down"))
    if action == "home":
        return "a.press_home()"
    if action == "launch":
        return "a.launch_app(%s)" % _q(body.get("bundle", ""))
    if action == "type":
        return "a.input_text(%s)" % _q(body.get("text", ""))
    return None


def script_from(lines: list[str], case_id: str = "REC-1", name: str = "Recorded flow") -> str:
    """A runnable script around recorded lines."""
    body = "\n".join("        " + line for line in lines) or "        pass"
    return ('"""%s, recorded in the iByte inspector. Review before running."""\n\n'
            "import automator as a\n\n\n"
            "with a.test_case(%s, %s):\n"
            "    with a.step(\"Recorded steps\"):\n%s\n") % (name, _q(case_id), _q(name), body)
