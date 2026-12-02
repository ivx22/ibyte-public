"""Apps on a phone, for the inspector's "Open app" list."""

from __future__ import annotations

import json
import os
import subprocess
import tempfile

APPLE_APPS = [
    ("Settings", "com.apple.Preferences"), ("Safari", "com.apple.mobilesafari"),
    ("App Store", "com.apple.AppStore"), ("Photos", "com.apple.mobileslideshow"),
    ("Camera", "com.apple.camera"), ("Messages", "com.apple.MobileSMS"),
    ("Phone", "com.apple.mobilephone"), ("Mail", "com.apple.mobilemail"),
    ("Calendar", "com.apple.mobilecal"), ("Clock", "com.apple.mobiletimer"),
    ("Notes", "com.apple.mobilenotes"), ("Maps", "com.apple.Maps"),
    ("Files", "com.apple.DocumentsApp"), ("Contacts", "com.apple.MobileAddressBook"),
    ("Calculator", "com.apple.calculator"), ("Health", "com.apple.Health"),
]


def parse_devicectl(listing: dict) -> list[dict]:
    out = []
    for app in (listing.get("result") or {}).get("apps") or []:
        bundle = app.get("bundleIdentifier")
        if bundle and not bundle.endswith(".xctrunner"):          # skip the XCUITest helper
            out.append({"name": app.get("name") or bundle, "bundle": bundle})
    return out


def parse_ideviceinstaller(text: str) -> list[dict]:
    """ideviceinstaller -l: a header, then lines like: org.x.app, "440", "Name"."""
    out = []
    for line in (text or "").splitlines()[1:]:
        parts = [p.strip().strip('"') for p in line.split(",")]
        if parts and parts[0] and not parts[0].endswith(".xctrunner"):
            out.append({"name": parts[2] if len(parts) > 2 and parts[2] else parts[0], "bundle": parts[0]})
    return out


def merged(installed: list[dict]) -> list[dict]:
    """Installed apps A-Z, then Apple's apps not already listed."""
    mine = sorted(installed, key=lambda a: a["name"].lower())
    seen = {a["bundle"] for a in mine}
    return [dict(a, apple=False) for a in mine] + \
           [{"name": n, "bundle": b, "apple": True} for n, b in APPLE_APPS if b not in seen]


def installed_apps(udid: str) -> list[dict]:
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "apps.json")
        try:
            subprocess.run(["xcrun", "devicectl", "device", "info", "apps", "--device", udid,
                            "--json-output", path], capture_output=True, timeout=30)
            with open(path) as handle:
                apps = parse_devicectl(json.load(handle))
            if apps:
                return merged(apps)
        except (OSError, ValueError, subprocess.SubprocessError):
            pass
    try:                                             # iOS 16 and older
        out = subprocess.run(["ideviceinstaller", "-u", udid, "-l"], capture_output=True, text=True, timeout=30)
        return merged(parse_ideviceinstaller(out.stdout))
    except (OSError, subprocess.SubprocessError):
        return merged([])
