"""Is XCUITest's helper app (WebDriverAgent) on the phone, signed by our team, and not expired?"""

from __future__ import annotations

import argparse
import fnmatch
import os
import plistlib
import re
import subprocess
import sys
import tempfile
from datetime import datetime, timedelta, timezone

from runner import devices

WARN_BEFORE = timedelta(hours=24)
WDA_PROJECT = os.path.expanduser(
    "~/.appium/node_modules/appium-xcuitest-driver/node_modules/appium-webdriveragent/"
    "WebDriverAgent.xcodeproj")
RESIGN_FIX = "Re-sign it: tools/resign_wda.sh --udid %s"


def runner_bundle(base: str) -> str:
    """Xcode installs the UI-test runner as <PRODUCT_BUNDLE_IDENTIFIER>.xctrunner."""
    return base if base.endswith(".xctrunner") else base + ".xctrunner"


# ---------------- pure ----------------

def profile_covers(app_id: str, team: str, bundle: str) -> bool:
    """A profile's application-identifier ("TEAM.bundle" or "TEAM.*") covers bundle."""
    want_team, _, pattern = (app_id or "").partition(".")
    return (not team or want_team == team) and fnmatch.fnmatchcase(bundle, pattern or "-")


def classify_signing(installed: bool | None, profiles: list[dict], team: str, bundle: str,
                     now: datetime) -> dict:
    """profiles: [{"team", "app_id", "expires"}] found on the phone."""
    mine = [p for p in profiles if profile_covers(p.get("app_id"), team, bundle)]
    others = [p for p in profiles if profile_covers(p.get("app_id"), "", bundle) and p not in mine]
    if installed is False:
        return {"status": "missing", "ok": True,
                "message": "XCUITest app not installed yet; Appium installs it on the first run"}
    if not mine:
        if others:
            teams = ", ".join(sorted({p.get("team") or "?" for p in others}))
            return {"status": "wrong_team", "ok": False,
                    "message": "XCUITest app is signed by another team (%s), not %s" % (teams, team)}
        if installed is None:
            return {"status": "unknown", "ok": True, "message": "signing could not be read; carrying on"}
        return {"status": "missing", "ok": True,
                "message": "no signing profile for the XCUITest app yet; Appium signs it on the first run"}
    best = max(mine, key=lambda p: p["expires"])
    left = best["expires"] - now
    when = best["expires"].astimezone().strftime("%a %d %b %H:%M")
    if left <= timedelta(0):
        return {"status": "expired", "ok": False,
                "message": "XCUITest app signing expired on %s" % when, "expires": best["expires"]}
    days = left.days
    span = ("%d day%s" % (days, "" if days == 1 else "s")) if days else (
        "%d hour%s" % (left.seconds // 3600, "" if left.seconds // 3600 == 1 else "s"))
    if left < WARN_BEFORE:
        return {"status": "warn", "ok": True, "expires": best["expires"],
                "message": "XCUITest app signing expires in %s (%s). Re-sign it soon" % (span, when)}
    return {"status": "ok", "ok": True, "expires": best["expires"],
            "message": "XCUITest app signed by %s, valid until %s (%s left)"
                       % (best.get("team") or "your team", when, span)}


# Problems only the tester can fix, on the phone: title, numbered steps, message once fixed.
PHONE_FIXES = {
    "untrusted": ("The iPhone does not trust the developer certificate yet.",
                  ["Settings > General > VPN & Device Management",
                   'Under "Developer App", tap your developer account',
                   "Tap Trust, then Trust again to confirm"],
                  "certificate trusted"),
    "locked": ("The iPhone is locked.", ["Unlock it"], "iPhone unlocked"),
    "devmode": ("Developer Mode is off on the iPhone.",
                ["Settings > Privacy & Security > Developer Mode > On",
                 "Restart the phone when it asks, then confirm Turn On"],
                "Developer Mode is on"),
}


def xcode_failure_kind(log: str) -> str | None:
    """Which known failure an Xcode / Appium error is: untrusted, locked, devmode, wrong_team, or None when it is something else."""
    text = log or ""
    if "is not trusted" in text or "Untrusted Developer" in text \
            or "has not been explicitly trusted" in text:
        return "untrusted"
    if "could not be, unlocked" in text or "BSErrorCodeDescription=Locked" in text:
        return "locked"
    if "Developer Mode" in text and "disabled" in text:
        return "devmode"
    if "application-identifier" in text and ("mismatch" in text or "does not match" in text):
        return "wrong_team"
    return None


def fix_lines(kind: str) -> list[str]:
    """The title and numbered steps for a phone fix, one line each."""
    title, steps, _ = PHONE_FIXES[kind]
    return [title, "On the iPhone:"] + ["  %d. %s" % (i, step) for i, step in enumerate(steps, 1)]


def xcode_failure_hint(log: str) -> str | None:
    """Plain-language fix for the Xcode failures we know."""
    kind = xcode_failure_kind(log)
    if kind in PHONE_FIXES:
        return " ".join(fix_lines(kind))
    if kind == "wrong_team":
        return "Another team's XCUITest app is on the phone. Re-sign it: tools/resign_wda.sh --resign"
    return None


# ---------------- host ----------------

def _cmd(cmd, timeout=30) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)


def is_installed(udid: str, bundle: str) -> bool | None:
    try:
        out = _cmd(["xcrun", "devicectl", "device", "info", "apps", "--device", udid,
                    "--bundle-id", bundle])
    except (OSError, subprocess.SubprocessError):
        return None
    if out.returncode == 0 and "No devices" not in out.stdout:
        return bundle in out.stdout
    try:                                   # iOS 16 and older: devicectl cannot list their apps
        out = _cmd(["ideviceinstaller", "-u", udid, "-l"])
    except (OSError, subprocess.SubprocessError):
        return None
    return bundle in out.stdout if out.returncode == 0 else None


def read_profiles(udid: str, bundle: str) -> list[dict] | None:
    """Profiles on the phone that could sign bundle (exact name or wildcard)."""
    try:
        listing = _cmd(["ideviceprovision", "-u", udid, "list"])
    except (OSError, subprocess.SubprocessError):
        return None
    if listing.returncode != 0:
        return None
    ids = [m.group(1) for m in re.finditer(r"^([0-9a-fA-F-]{36}) - .*?: (.+)$", listing.stdout, re.M)
           if m.group(2).strip() in (bundle, "*")]
    found = []
    with tempfile.TemporaryDirectory() as tmp:
        for pid in ids:
            _cmd(["ideviceprovision", "-u", udid, "copy", pid, tmp])
            path = os.path.join(tmp, pid + ".mobileprovision")
            if not os.path.exists(path):
                continue
            decoded = _cmd(["security", "cms", "-D", "-i", path])
            try:
                plist = plistlib.loads(decoded.stdout.encode())
            except Exception:
                continue
            expires = plist.get("ExpirationDate")
            if expires and expires.tzinfo is None:
                expires = expires.replace(tzinfo=timezone.utc)
            found.append({"id": pid, "team": (plist.get("TeamIdentifier") or [""])[0],
                          "app_id": (plist.get("Entitlements") or {}).get("application-identifier", ""),
                          "expires": expires})
    return [p for p in found if p["expires"]]


def check(udid: str, team: str | None = None, base_bundle: str | None = None) -> dict:
    team = team if team is not None else os.environ.get("IBYTE_TEAM_ID", "")
    base = base_bundle or os.environ.get("IBYTE_WDA_BUNDLE_ID", "") or "com.facebook.WebDriverAgentRunner"
    bundle = runner_bundle(base)
    profiles = read_profiles(udid, bundle)
    result = classify_signing(is_installed(udid, bundle) if profiles is not None else None,
                              profiles or [], team, bundle, datetime.now(timezone.utc))
    result["bundle"] = bundle
    return result


# ---------------- re-sign ----------------

def resign(udid: str, team: str, base: str, say=print, ask=input, on_untrusted=None) -> bool:
    """Build, sign, install and launch WebDriverAgent once, then stop it."""
    bundle = runner_bundle(base)
    before = check(udid, team, base)
    if before["status"] == "wrong_team":
        say("[sign] %s. Removing it first..." % before["message"])
        _cmd(["xcrun", "devicectl", "device", "uninstall", "app", "--device", udid, bundle], timeout=60)
    attempt = 0
    while True:
        attempt += 1
        if attempt == 1:
            say("[sign] building and signing for team %s (this takes a minute)..." % team)
        proc = subprocess.Popen(
            ["xcodebuild", "-project", WDA_PROJECT, "-scheme", "WebDriverAgentRunner",
             "-destination", "id=%s" % udid, "-allowProvisioningUpdates",
             "-allowProvisioningDeviceRegistration",
             "DEVELOPMENT_TEAM=%s" % team, "PRODUCT_BUNDLE_IDENTIFIER=%s" % base,
             "CODE_SIGN_STYLE=Automatic", "test"],
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        log = []
        for line in proc.stdout:
            log.append(line)
            if "ServerURLHere" in line:       # installed and launched: signing is good
                proc.terminate()
                proc.wait(timeout=30)
                after = check(udid, team, base)
                say("[sign] ✓ re-signed. %s" % after["message"])
                return True
        proc.wait()
        hint = xcode_failure_hint("".join(log))
        untrusted = xcode_failure_kind("".join(log)) == "untrusted"
        if untrusted and on_untrusted is not None and attempt > 1:
            say("[sign] still not trusted")          # the steps were already shown once
        else:
            say("[sign] ✗ xcodebuild ended with code %s" % proc.returncode)
            for line in [l for l in log if "error:" in l][-5:]:
                say("        " + line.rstrip())
            if hint and not (untrusted and on_untrusted is not None):  # on_untrusted prints the steps
                say("[sign] " + hint)
        if untrusted:
            if on_untrusted is not None:
                if on_untrusted():
                    say("[sign] checking again...")
                    continue
                return False
            if attempt == 1:
                ask("[sign] Press Enter once you have tapped Trust on the phone, to try again...")
                continue
        return False


def main() -> int:
    parser = argparse.ArgumentParser(description="XCUITest app signing: check or re-sign.")
    parser.add_argument("--udid", help="one phone (default: every attached phone)")
    parser.add_argument("--resign", action="store_true", help="re-sign phones that need it")
    parser.add_argument("--force", action="store_true", help="with --resign: re-sign even if still valid")
    args = parser.parse_args()
    team = os.environ.get("IBYTE_TEAM_ID", "")
    base = os.environ.get("IBYTE_WDA_BUNDLE_ID", "")
    if args.resign and not (team and base):
        print("Set IBYTE_TEAM_ID and IBYTE_WDA_BUNDLE_ID (tools/ibyte.local.env) first.")
        return 2
    udids = [args.udid] if args.udid else devices.connected_udids()
    if not udids:
        print("No phone attached. Connect one with a cable and tap Trust.")
        return 1
    bad = 0
    for udid in udids:
        facts = devices.device_facts(udid)
        name = "%s (%s)" % (facts.get("name") or udid, facts.get("model") or "?")
        result = check(udid, team, base)
        mark = {"ok": "✓", "warn": "⚠", "missing": "•", "unknown": "?"}.get(result["status"], "✗")
        print("%s %s: %s" % (mark, name, result["message"]))
        due = result["status"] in ("warn", "expired", "wrong_team") or args.force
        if args.resign and due:
            bad += 0 if resign(udid, team, base) else 1
        elif not result["ok"]:
            bad += 1
            print("  " + RESIGN_FIX % udid)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
