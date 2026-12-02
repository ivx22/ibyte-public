"""IOSBridge: Far_Auto's bridge API on top of a Backend."""

from __future__ import annotations

import base64
import io
import json
import logging
import os
import time

from .backend import Backend

log = logging.getLogger("ibyte.bridge")

TYPE_PREFIX = "XCUIElementType"
SCROLLABLE_TYPES = ("XCUIElementTypeScrollView", "XCUIElementTypeTable",
                    "XCUIElementTypeCollectionView", "XCUIElementTypeWebView")

FAST_FIND_MAX = 12
# A tree is reused only within this window and never across an action.
TREE_CACHE_SEC = 1.0
JPEG_QUALITY = 80
# A drag shorter than this is read by iOS as a tap on whatever is underneath.
MIN_SCROLL_TRAVEL = 80


def full_type(value) -> str:
    """The tree says 'Switch', a native query says 'XCUIElementTypeSwitch'."""
    value = value or ""
    return value if not value or value.startswith(TYPE_PREFIX) else TYPE_PREFIX + value


def canonical(nodes: list) -> list:
    """The one order and identity findNodes results have, whichever path produced them."""
    def key(node):
        try:
            left, top, right, bottom = [int(v) for v in node["bounds"].split(",")]
        except (KeyError, ValueError, AttributeError):
            left = top = right = bottom = 0
        return (top, left, -((right - left) * (bottom - top)), node.get("type", ""))

    seen, out = set(), []
    for node in sorted(nodes, key=key):
        identity = (node.get("type"), node.get("id"), node.get("text"),
                    node.get("desc"), node.get("bounds"))
        if identity in seen:
            continue
        seen.add(identity)
        out.append(node)
    return out


def _truthy(value) -> bool:
    """The tree reports booleans as "1"/"0"; other driver versions use bools or "true"/"false"."""
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in ("true", "1", "yes")


class IOSBridge:
    def __init__(self, backend: Backend):
        self._backend = backend
        self._warned: set[str] = set()
        self._cached_tree = None
        self._cached_at = 0.0
        self._slow_queries: set = set()      # queries that matched too much for the fast path
        self._parity = os.environ.get("IBYTE_FIND_PARITY") == "1"

    # Unimplemented calls log once and return None.

    def __getattr__(self, name: str):
        def unsupported(*_args, **_kwargs):
            if name not in self._warned:
                self._warned.add(name)
                log.info("%s: not supported on iOS", name)
            return None
        return unsupported

    # The API never raises; the backend may.

    def _safe(self, what: str, fn, default=None):
        try:
            return fn()
        except Exception as exc:
            log.warning("%s failed: %s", what, exc)
            return default

    # ---------------- tree ----------------

    def _reshape(self, node: dict) -> dict:
        """One XCUITest source node into Far_Auto's node shape."""
        rect = node.get("rect") or {}
        x, y = int(rect.get("x", 0)), int(rect.get("y", 0))
        w, h = int(rect.get("width", 0)), int(rect.get("height", 0))
        label = node.get("label") or ""
        value = node.get("value")
        value = "" if value is None else str(value)
        return {
            # keys automator.py reads
            "bounds": "%d,%d,%d,%d" % (x, y, x + w, y + h),
            "text": label or value,          # label, falling back to value
            "desc": label,
            "children": [self._reshape(c) for c in (node.get("children") or [])],
            # the resource id key: iOS accessibility identifier
            "id": node.get("name") or "",
            # iOS extras
            "type": full_type(node.get("type")),
            "value": value,
            "enabled": _truthy(node.get("isEnabled")),
            "visible": _truthy(node.get("isVisible")),
        }

    def _tree(self) -> dict | None:
        if self._cached_tree is not None and time.time() - self._cached_at < TREE_CACHE_SEC:
            return self._cached_tree
        source = self._safe("source", self._backend.source)
        if not isinstance(source, dict):
            return None
        self._cached_tree = self._reshape(source)
        self._cached_at = time.time()
        return self._cached_tree

    def _acted(self) -> None:
        """Anything that can change the screen drops the cached tree."""
        self._cached_tree = None

    def _do(self, what: str, fn) -> bool:
        """Run one action against the backend: True on success, False on any failure."""
        self._acted()
        try:
            fn()
            return True
        except Exception as exc:
            log.warning("%s failed: %s", what, exc)
            return False

    def getRoot(self):
        tree = self._tree()
        return json.dumps(tree) if tree else None

    def dumpTree(self):
        tree = self._tree()
        return json.dumps({"root": tree}) if tree else json.dumps({"root": None})

    def findNodes(self, resource_id=None, text=None, desc=None, exact=False):
        exact = bool(exact)
        query = (resource_id, text, desc, exact)
        if all(v in (None, "") for v in query[:3]):
            return json.dumps([])
        fast = None if query in self._slow_queries else self._find_native(query)
        if fast is not None and not self._parity:
            return json.dumps(fast)
        slow = self._find_in_tree(query)
        if fast is not None and self._strip(fast) != self._strip(slow):
            again = self._find_native(query)
            if again is not None and self._strip(again) != self._strip(slow):
                log.warning("find parity mismatch for %r: native=%s tree=%s",
                            query, self._strip(again), self._strip(slow))
            else:
                log.warning("find parity: %r differed only while the screen was changing", query)
        return json.dumps(slow)

    @staticmethod
    def _strip(nodes):
        return [(n.get("type"), n.get("id"), n.get("text"), n.get("bounds")) for n in nodes]

    def _find_native(self, query):
        """Matches from one native query, or None when the tree must answer instead."""
        resource_id, text, desc, exact = query
        try:
            found = self._backend.find(name=resource_id, text=text, label=desc, exact=exact)
        except NotImplementedError:
            return None
        except Exception as exc:
            log.warning("native find failed, using the tree: %s", exc)
            return None
        if len(found) > FAST_FIND_MAX:
            self._slow_queries.add(query)       # next time go straight to the tree
            return None
        nodes = [self._node_from_native(el) for el in found]
        if any(not node["text"] for node in nodes):
            return None
        return canonical(nodes)

    @staticmethod
    def _node_from_native(element: dict) -> dict:
        rect = element.get("rect") or {}
        x, y = int(rect.get("x", 0)), int(rect.get("y", 0))
        w, h = int(rect.get("width", 0)), int(rect.get("height", 0))
        label, value = element.get("label") or "", element.get("value") or ""
        return {
            "bounds": "%d,%d,%d,%d" % (x, y, x + w, y + h),
            "text": label or value,
            "desc": label,
            "children": [],
            "id": element.get("name") or "",
            "type": full_type(element.get("type")),
            "value": value,
            "enabled": bool(element.get("enabled")),
            "visible": bool(element.get("visible")),
        }

    def _find_in_tree(self, query):
        resource_id, text, desc, exact = query
        tree = self._tree()
        if not tree:
            return []
        wanted = (("id", resource_id), ("text", text), ("desc", desc))
        out = []
        stack = [tree]
        while stack:                     # iterative: a deep tree must not hit the recursion limit
            node = stack.pop()
            if self._matches(node, wanted, exact):
                out.append(node)
            stack.extend(reversed(node.get("children") or []))
        return canonical(out)

    @staticmethod
    def _matches(node: dict, wanted, exact: bool) -> bool:
        """Far_Auto rules: criteria are ANDed, case-insensitive substring unless exact."""
        criteria = [(key, val) for key, val in wanted if val not in (None, "")]
        if not criteria:
            return False
        for key, val in criteria:
            actual = node.get(key) or ""
            if exact:
                if actual != val:
                    return False
            elif str(val).lower() not in str(actual).lower():
                return False
        return True

    def getNodeByPath(self, path):
        tree = self._tree()
        if not tree or not path:
            return None
        node = tree
        for part in str(path).split("/"):
            part = part.strip()
            if not part or part == "root":
                continue
            try:
                node = (node.get("children") or [])[int(part)]
            except (ValueError, IndexError, AttributeError, TypeError):
                return None
        return json.dumps(node)

    # ---------------- gestures ----------------

    def click(self, x, y):
        return self._do("click", lambda: self._backend.tap(x, y))

    def doubleTap(self, x, y):
        return self._do("doubleTap", lambda: self._backend.double_tap(x, y))

    def longPress(self, x, y, duration_ms=1000):
        return self._do("longPress", lambda: self._backend.long_press(x, y, int(duration_ms)))

    def swipe(self, x1, y1, x2, y2, duration_ms=300):
        return self._do("swipe",
                        lambda: self._backend.swipe(x1, y1, x2, y2, int(duration_ms)))

    def drag(self, x1, y1, x2, y2, duration_ms=600, hold_ms=300):
        """A slow drag that ends with the finger held still: moves a list by the distance dragged, with no momentum."""
        return self._do("drag", lambda: self._backend.swipe(
            x1, y1, x2, y2, int(duration_ms), int(hold_ms)))

    def scroll(self, direction="down"):
        """Swipe inside the first scrollable element, or the window if there is none."""
        target = self._first_scrollable() or self._window_rect()
        if not target:
            return False
        left, top, right, bottom = target
        cx = (left + right) / 2
        high = top + (bottom - top) * 0.25
        low = top + (bottom - top) * 0.75
        mid_y = (top + bottom) / 2
        inset_x = (right - left) * 0.25
        moves = {
            "down":  (cx, low, cx, high),              # content moves up, we see further down
            "up":    (cx, high, cx, low),
            "left":  (right - inset_x, mid_y, left + inset_x, mid_y),
            "right": (left + inset_x, mid_y, right - inset_x, mid_y),
        }
        move = moves.get(str(direction).lower())
        if not move:
            return False
        if abs(move[2] - move[0]) + abs(move[3] - move[1]) < MIN_SCROLL_TRAVEL:
            log.warning("scroll refused: %d points of travel would be a tap, not a scroll",
                        abs(move[2] - move[0]) + abs(move[3] - move[1]))
            return False
        return self.swipe(move[0], move[1], move[2], move[3], 400)

    def _first_scrollable(self):
        """Frame of the first visible scrollable, by native query when there is one."""
        try:
            found = self._backend.find(types=SCROLLABLE_TYPES)
            nodes = canonical([self._node_from_native(el) for el in found])
        except Exception:
            nodes = None
        if nodes is None:
            tree = self._tree()
            nodes, stack = [], [tree] if tree else []
            while stack:
                node = stack.pop()
                if node.get("type") in SCROLLABLE_TYPES:
                    nodes.append(node)
                stack.extend(reversed(node.get("children") or []))
            nodes = canonical(nodes)
        size = self._window_rect()
        best, best_area = None, 0
        for node in nodes:
            try:
                left, top, right, bottom = [int(v) for v in node["bounds"].split(",")]
            except (ValueError, KeyError):
                continue
            if size:                                  # the part that is on screen
                left, top = max(left, 0), max(top, 0)
                right, bottom = min(right, size[2]), min(bottom, size[3])
            area = max(0, right - left) * max(0, bottom - top)
            if area > best_area:
                best, best_area = (left, top, right, bottom), area
        return best

    def _window_rect(self):
        size = self._safe("window_size", self._backend.window_size)
        if not size:
            return None
        return 0, 0, int(size[0]), int(size[1])

    # ---------------- text ----------------

    def inputText(self, text, replace=True):
        return self._do("inputText",
                        lambda: self._backend.type_text(str(text), bool(replace)))

    # ---------------- apps ----------------

    def launchApp(self, package_name):
        return self._do("launchApp", lambda: self._backend.activate_app(str(package_name)))

    def pressHome(self):
        return self._do("pressHome", self._backend.press_home)

    def getCurrentPackage(self):
        return self._safe("getCurrentPackage", self._backend.active_app)

    # ---------------- screen ----------------

    def getScreenSize(self):
        size = self._safe("getScreenSize", self._backend.window_size)
        return "%d,%d" % (size[0], size[1]) if size else None

    def takeScreenshot(self):
        """base64 JPEG string, as automator.take_screenshot() promises."""
        data = self._safe("takeScreenshot", self._backend.screenshot)
        if not data:
            return None
        try:
            from PIL import Image
            out = io.BytesIO()
            Image.open(io.BytesIO(data)).convert("RGB").save(out, "JPEG", quality=JPEG_QUALITY)
            data = out.getvalue()
        except Exception as exc:
            log.warning("JPEG conversion failed, returning the original image: %s", exc)
        return base64.b64encode(data).decode("ascii")
