"""Know where you are before acting, check what happened after."""

from __future__ import annotations

import base64
import json
import os
import time
from datetime import datetime


class Stop(Exception):
    """The screen was not what the step required."""


def walk(tree):
    stack = [tree] if tree else []
    while stack:
        node = stack.pop()
        yield node
        stack.extend(reversed(node.get("children") or []))


def visible_nodes(tree, text=None, id_=None, kind=None, exact=True):
    out = []
    for n in walk(tree):
        if not n.get("visible"):
            continue
        if kind and not n.get("type", "").endswith(kind):
            continue
        for want, have in ((text, n.get("text") or ""), (id_, n.get("id") or "")):
            if want is not None and not (have == want if exact else want.lower() in have.lower()):
                break
        else:
            try:
                l, t, r, b = [int(v) for v in n["bounds"].split(",")]
            except (KeyError, ValueError):
                continue
            if r > l and b > t:
                out.append(n)
    return sorted(out, key=lambda n: [int(v) for v in n["bounds"].split(",")][1])


def identify(detectors, tree) -> str:
    for name, test in detectors.items():
        try:
            if test(tree):
                return name
        except Exception:
            continue
    return "unknown"


class Guard:
    def __init__(self, bridge, detectors, out_dir="files/guard", say=print):
        self.b = bridge
        self.detectors = detectors
        self.say = say
        self.dir = os.path.join(out_dir, datetime.now().strftime("%Y-%m-%d_%H-%M-%S"))
        os.makedirs(self.dir, exist_ok=True)
        self.seq = 0

    def tree(self):
        self.b._acted()
        return self.b._tree() or {}

    def where(self, tree=None) -> str:
        return identify(self.detectors, tree if tree is not None else self.tree())

    def windows(self, tree=None) -> int:
        tree = tree if tree is not None else self.tree()
        return len([w for w in tree.get("children") or [] if w.get("type") == "XCUIElementTypeWindow"])

    def record(self, label, tree=None):
        self.seq += 1
        stem = os.path.join(self.dir, "%02d_%s" % (self.seq, label))
        json.dump(tree if tree is not None else self.tree(), open(stem + ".tree.json", "w"))
        shot = self.b.takeScreenshot()
        if shot:
            open(stem + ".jpg", "wb").write(base64.b64decode(shot))
        return stem

    def stop(self, why, tree=None):
        stem = self.record("STOP", tree)
        self.say("STOP: %s (saved %s)" % (why, stem))
        raise Stop(why)

    def expect(self, *names):
        tree = self.tree()
        here = self.where(tree)
        if here not in names:
            self.stop("expected %s, found %s" % ("/".join(names), here), tree)
        return tree

    def wait_for(self, names, timeout=6.0, poll=0.4):
        names = (names,) if isinstance(names, str) else tuple(names)
        end, here, tree = time.time() + timeout, None, None
        while time.time() < end:
            tree = self.tree()
            here = self.where(tree)
            if here in names:
                return tree
            time.sleep(poll)
        self.stop("waited %.0fs for %s, still on %s" % (timeout, "/".join(names), here), tree)

    def tap_node(self, node):
        l, t, r, b = [int(v) for v in node["bounds"].split(",")]
        return self.b.click((l + r) / 2.0, (t + b) / 2.0)

    def tap_text(self, text, on, then=None, kind=None, exact=True, timeout=6.0):
        """Tap a visible element by its text, only on screen `on`; then wait for `then`."""
        tree = self.expect(*((on,) if isinstance(on, str) else on))
        hits = visible_nodes(tree, text=text, kind=kind, exact=exact)
        if not hits:
            self.stop("'%s' is not on %s" % (text, self.where(tree)), tree)
        self.tap_node(hits[0])
        self.say("tapped '%s'" % text)
        return self.wait_for(then, timeout) if then else None

    def tap_id(self, id_, on, then=None, kind=None, timeout=6.0):
        tree = self.expect(*((on,) if isinstance(on, str) else on))
        hits = visible_nodes(tree, id_=id_, kind=kind)
        if not hits:
            self.stop("element '%s' is not on %s" % (id_, self.where(tree)), tree)
        self.tap_node(hits[0])
        self.say("tapped element '%s'" % id_)
        return self.wait_for(then, timeout) if then else None

    def tap_point(self, x, y, on, then=None, label="point", timeout=6.0):
        """A coordinate tap, allowed only when the screen is `on`."""
        self.expect(*((on,) if isinstance(on, str) else on))
        self.b.click(x, y)
        self.say("tapped %s at %d,%d" % (label, x, y))
        return self.wait_for(then, timeout) if then else None
