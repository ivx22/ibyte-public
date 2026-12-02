"""Run queue: one run per phone at a time; later runs on that phone wait their turn."""

from __future__ import annotations


def next_runs(queue: list[dict], busy: set[str]) -> list[dict]:
    """The items to start now: the oldest waiting item of every phone that is idle."""
    picked, phones = [], set()
    for item in queue:
        udid = item["udid"]
        if udid in busy or udid in phones:
            continue
        picked.append(item)
        phones.add(udid)
    return picked


def runs_ahead(queue: list[dict], run: str, busy: set[str]) -> int | None:
    """How many runs go before this one on its phone (the running one counts)."""
    for i, item in enumerate(queue):
        if item["run"] == run:
            before = sum(1 for other in queue[:i] if other["udid"] == item["udid"])
            return before + (1 if item["udid"] in busy else 0)
    return None
