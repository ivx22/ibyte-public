"""Pre-run environment checks that hold for any app."""

from __future__ import annotations

from runner.guard import visible_nodes

# iOS writes "Auto-Lock" with a non-breaking hyphen on some versions.
_DASHES = dict.fromkeys(map(ord, "‐‑‒–—−"), "-")


def _norm(s) -> str:
    return " ".join(str(s or "").translate(_DASHES).split()).lower()


def _box(n):
    return [int(v) for v in n["bounds"].split(",")]


def _autolock_rows(tree):
    return [n for n in visible_nodes(tree)
            if _norm(n.get("desc") or n.get("text")) == "auto-lock"]


def autolock_row(tree):
    """The Auto-Lock node to tap (the widest one, i.e."""
    rows = _autolock_rows(tree)
    return max(rows, key=lambda n: _box(n)[2] - _box(n)[0]) if rows else None


def autolock_value(tree) -> str | None:
    """The value shown on the Auto-Lock row of Settings > Display & Brightness, e.g."""
    rows = _autolock_rows(tree)
    for row in rows:
        value = (row.get("value") or "").strip()
        if value and _norm(value) != "auto-lock":
            return value
    for row in rows:
        l, t, r, b = _box(row)
        mid = (t + b) / 2
        beside = [n for n in visible_nodes(tree, kind="StaticText")
                  if n is not row and _box(n)[0] >= r - 2
                  and abs((_box(n)[1] + _box(n)[3]) / 2 - mid) <= 12
                  and _norm(n.get("text")) not in ("", "auto-lock")]
        if beside:
            return (min(beside, key=lambda n: _box(n)[0]).get("text") or "").strip()
    return None


def autolock_ok(value) -> bool:
    """Only Never keeps the phone awake for a whole run."""
    return _norm(value) == "never"
