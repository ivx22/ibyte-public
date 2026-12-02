"""Disk used by runs, and which old runs a cleanup removes."""

from __future__ import annotations

import os

DAY_MS = 24 * 3600 * 1000


def old_runs(records: list[dict], now_ms: int, days: int, keep: set[str]) -> list[str]:
    """Run names started more than `days` ago, except those in `keep` (running or queued)."""
    cutoff = now_ms - days * DAY_MS
    return [r["run"] for r in records
            if r.get("run") and r["run"] not in keep and (r.get("started_at") or now_ms) < cutoff]


def folder_size(path: str) -> int:
    total = 0
    for base, _, files in os.walk(path):
        for name in files:
            try:
                total += os.path.getsize(os.path.join(base, name))
            except OSError:
                pass
    return total
