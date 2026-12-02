"""Is this phone ready to run a script?"""

from __future__ import annotations

from runner.devices import MIN_IOS_MAJOR

FIRST_WDA_PORT = 8100


def classify(facts: dict) -> dict:
    """facts -> {"status": "ready"|"blocked", "blocker": str|None, "fix": str|None}."""
    if not facts.get("ios") and not facts.get("name"):
        return {"status": "blocked", "blocker": "Not paired with this Mac",
                "fix": "Unlock the phone and tap Trust when it asks about this computer. "
                       "Then press Re-check."}
    if not facts.get("supported"):
        return {"status": "blocked",
                "blocker": "iOS %s is below the supported floor (%d)" % (facts.get("ios") or "unknown", MIN_IOS_MAJOR),
                "fix": "Update the phone to iOS %d or later." % MIN_IOS_MAJOR}
    if facts.get("xcode_supported") is False:
        return {"status": "blocked",
                "blocker": "iOS %s is not supported by Xcode %s on this Mac" % (facts.get("ios"), facts.get("xcode") or ""),
                "fix": "Nothing can be installed on this phone with this Xcode. Use a phone on a newer iOS, "
                       "or set up an older Xcode for it."}
    sign = facts.get("signing") or {}
    if sign.get("status") in ("expired", "wrong_team"):
        return {"status": "blocked", "blocker": sign.get("message"),
                "fix": "Press Re-sign below (about a minute). If the phone asks, trust the developer in "
                       "Settings > General > VPN & Device Management.", "resign": True}
    return {"status": "ready", "blocker": None, "fix": None}


def assign_ports(udids: list[str], pinned: dict[str, int] | None = None) -> dict[str, int]:
    """One WDA port per phone."""
    pinned = dict(pinned or {})
    taken = set(pinned.values())
    ports = {}
    next_port = FIRST_WDA_PORT
    for udid in sorted(udids):
        if udid in pinned:
            ports[udid] = pinned[udid]
            continue
        while next_port in taken:
            next_port += 1
        ports[udid] = next_port
        taken.add(next_port)
    return ports


def parse_xcode_udids(listing: dict) -> set[str]:
    """devicectl list devices --json-output -> UDIDs this Xcode can build to."""
    out = set()
    for device in (listing.get("result") or {}).get("devices") or []:
        udid = (device.get("hardwareProperties") or {}).get("udid")
        state = (device.get("connectionProperties") or {}).get("pairingState")
        if udid and state != "unsupported":
            out.add(udid)
    return out
