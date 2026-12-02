"""Add a phone: walk a new iPhone/iPad from "just plugged in" to "ready", for any model."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
import time

from runner import devices, signing
from runner.devices import MIN_IOS_MAJOR, parse_version
from runner.readiness import assign_ports

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LOGS, RESULTS = os.path.join(ROOT, "logs"), os.path.join(ROOT, "results")
LOCAL_DEVICES = os.path.join(ROOT, "devices.local.json")
SMOKE = os.path.join(ROOT, "scripts", "settings_spike.py")
POLL = 3

# step id, title, seconds to wait for the tester, steps shown while waiting
STEPS = [
    ("usb", "Plugged in", 120, ["Connect the phone to this Mac with a data cable"]),
    ("paired", "Trusts this Mac", 120, ["Unlock the phone", "Tap Trust when it asks about this computer",
                                         "Enter the phone's passcode"]),
    ("ios", "iOS supported", 0, ["Update the phone (Settings > General > Software Update), "
                                  "or use an Xcode that still supports this iOS"]),
    ("devmode", "Developer Mode on", 300, ["Settings > Privacy & Security > Developer Mode > On",
                                           "Tap Restart, then after the restart tap Turn On",
                                           "Enter the passcode"]),
    ("ddi", "Developer services ready", 180, ["Nothing to do: the Mac is preparing the phone (keep it unlocked)"]),
]


# ---------------- pure ----------------

def assess(usb: bool, details: dict | None) -> dict:
    """Which of the Mac-side steps are done."""
    d = details or {}
    ios = d.get("ios") or ""
    parsed = parse_version(ios)
    facts = {
        "usb": (usb, "on the cable" if usb else "not on the cable"),
        "paired": (d.get("paired") is True and d.get("usb_trusted") is not False,
                   "this Mac is trusted" if d.get("paired") and d.get("usb_trusted") is not False
                   else "the phone has not trusted this Mac yet" if d.get("usb_trusted") is False
                   else (d.get("pairing") or "not paired")),
        # xcode_sees False: this Xcode does not list the phone, so it cannot build onto it.
        "ios": (bool(parsed) and parsed[0] >= MIN_IOS_MAJOR and d.get("xcode_sees") is not False,
                "iOS %s is not supported by Xcode %s on this Mac" % (ios, d.get("xcode") or "")
                if d.get("xcode_sees") is False else "iOS %s" % (ios or "unknown")),
        "devmode": (d.get("devmode") == "enabled", "Developer Mode %s" % (d.get("devmode") or "unknown")),
        "ddi": (d.get("ddi") is True, (d.get("ddi_note") or "ready") if d.get("ddi") else "not ready yet"),
    }
    out, blocked = {}, None
    for step, title, _, _ in STEPS:
        done, note = facts[step]
        if blocked:
            out[step] = (False, "waiting for: %s" % blocked)
        else:
            out[step] = (done, note)
            if not done:
                blocked = title
    return out


def next_port(local: dict, taken_by_others: set) -> int:
    used = {v.get("wda_port") for v in local.values() if v.get("wda_port")} | taken_by_others
    port = 8100
    while port in used:
        port += 1
    return port


# ---------------- host ----------------

def usb_trusted(udid: str) -> bool | None:
    """The USB (lockdown) pairing."""
    try:
        if subprocess.run(["idevicepair", "-u", udid, "validate"], capture_output=True, timeout=15).returncode == 0:
            return True
        return subprocess.run(["idevicepair", "-u", udid, "pair"], capture_output=True, timeout=15).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return None          # tool missing: fall back to Xcode's answer


def _out(cmd) -> str | None:
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=20)
        return r.stdout if r.returncode == 0 else None
    except (OSError, subprocess.SubprocessError):
        return None


def parse_devmode(listing: str | None, udid: str) -> str | None:
    """idevicedevmodectl list: a header, then "<udid>   enabled|disabled"."""
    for line in (listing or "").splitlines():
        parts = line.split()
        if len(parts) >= 2 and parts[0] == udid:
            return parts[1].lower()
    return None


def xcode_sees(udid: str) -> bool | None:
    """Does this Xcode list the phone as a build destination?"""
    raw = _out(["xcrun", "xcdevice", "list", "--timeout", "5"])
    try:
        return any(d.get("identifier") == udid for d in json.loads(raw))
    except (TypeError, ValueError):
        return None


def xcode_version() -> str | None:
    first = (_out(["xcodebuild", "-version"]) or "").split("\n")[0]
    return first.replace("Xcode ", "") or None


def read_details_usb(udid: str) -> dict:
    """The same facts from the USB tools."""
    trusted = usb_trusted(udid)
    info = lambda key: (_out(["ideviceinfo", "-u", udid, "-k", key]) or "").strip() or None
    mounted = _out(["ideviceimagemounter", "-u", udid, "list"])
    return {"pairing": "paired" if trusted else "unpaired", "paired": bool(trusted), "transport": "usb",
            "ios": info("ProductVersion") if trusted else None,
            "devmode": parse_devmode(_out(["idevicedevmodectl", "-u", udid, "list"]), udid) if trusted else None,
            # Not mounted yet is fine on iOS 16: Xcode mounts it when it signs the helper (step 7).
            "ddi": True if trusted else None,
            "ddi_note": "ready" if mounted and "Status: Complete" in mounted else "Xcode mounts them in step 7",
            "name": info("DeviceName") if trusted else None, "model": None,
            "product": info("ProductType") if trusted else None, "usb_trusted": trusted,
            "xcode_sees": xcode_sees(udid) if trusted else None, "xcode": xcode_version()}


def read_details(udid: str) -> dict | None:
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "d.json")
        try:
            subprocess.run(["xcrun", "devicectl", "device", "info", "details", "--device", udid,
                            "--json-output", path], capture_output=True, timeout=30)
            with open(path) as f:
                r = json.load(f).get("result") or {}
        except (OSError, ValueError, subprocess.SubprocessError):
            return None
    cp, dp, hp = r.get("connectionProperties") or {}, r.get("deviceProperties") or {}, r.get("hardwareProperties") or {}
    return {"pairing": cp.get("pairingState"), "paired": cp.get("pairingState") == "paired",
            "transport": cp.get("transportType"), "ios": dp.get("osVersionNumber"),
            "devmode": dp.get("developerModeStatus"), "ddi": dp.get("ddiServicesAvailable"),
            "name": dp.get("name"), "model": hp.get("marketingName"), "product": hp.get("productType"),
            "usb_trusted": usb_trusted(udid)} if dp.get("osVersionNumber") else read_details_usb(udid)


class Tee:
    def __init__(self, path):
        self.handle, self.out = open(path, "a", buffering=1), sys.stdout

    def write(self, text):
        self.out.write(text)
        self.handle.write(text)

    def flush(self):
        self.out.flush()
        self.handle.flush()


def say(line=""):
    print(line, flush=True)


class Setup:
    """Collects each step's outcome for the SETUP case in result.json."""

    def __init__(self):
        self.steps, self.checks = [], []
        self.started = int(time.time() * 1000)

    def record(self, title, ok, message, started):
        now = int(time.time() * 1000)
        self.steps.append({"name": title, "outcome": "passed" if ok else "failed",
                           "started_at": started, "finished_at": now})
        self.checks.append({"step": title, "ok": ok, "message": message})

    def case(self, name):
        bad = [c for c in self.checks if not c["ok"]]
        return {"id": "SETUP", "name": "Add %s" % name, "outcome": "failed" if bad else "passed",
                "message": bad[0]["message"] if bad else "", "started_at": self.started,
                "finished_at": int(time.time() * 1000), "steps": self.steps, "checks": self.checks,
                "artifacts": []}


def mac_steps(udid: str, setup: Setup) -> dict | None:
    """Steps 1-5."""
    total = len(STEPS) + 2
    for i, (step, title, wait, todo) in enumerate(STEPS, 1):
        started = int(time.time() * 1000)
        say("[add] ▶ %d/%d %s" % (i, total, title))
        deadline, told = time.time() + wait, False
        while True:
            usb = udid in devices.connected_udids()
            details = read_details(udid) if usb else None
            done, note = assess(usb, details)[step]
            if done:
                say("[add]   ✓ %s" % note)
                setup.record(title, True, note, started)
                break
            if not told:
                say("[add]   ✗ %s" % note)
                if wait:
                    say("[add]   On the phone:")
                    for n, line in enumerate(todo, 1):
                        say("[add]     %d. %s" % (n, line))
                    say("[add]   Waiting up to %d minutes..." % max(1, round(wait / 60)))
                else:
                    say("[add]   %s" % todo[0])
                told = True
            if time.time() >= deadline:
                setup.record(title, False, "%s: %s" % (title, note), started)
                say("[add] ✗ gave up waiting: %s" % title)
                return None
            time.sleep(POLL)
    return details


def save_name(udid: str, name: str, setup: Setup, total: int) -> int:
    started = int(time.time() * 1000)
    say("[add] ▶ 6/%d Name and port" % total)
    try:
        with open(LOCAL_DEVICES) as f:
            local = json.load(f)
    except (OSError, ValueError):
        local = {}
    mine = local.get(udid, {})
    # Ports the dashboard already gives other phones on the cable, so they keep theirs.
    others = [u for u in devices.connected_udids() if u != udid]
    pinned = {u: v["wda_port"] for u, v in local.items() if u != udid and v.get("wda_port")}
    taken = set(assign_ports(others, pinned).values())
    port = mine.get("wda_port")
    if not port or port in taken:
        port = next_port({u: v for u, v in local.items() if u != udid}, taken)
    local[udid] = {"name": name, "wda_port": port}
    with open(LOCAL_DEVICES, "w") as f:
        json.dump(local, f, indent=2)
    say("[add]   ✓ saved as \"%s\", XCUITest port %d" % (name, port))
    setup.record("Name and port", True, "%s, port %d" % (name, port), started)
    return port


def sign_step(udid: str, setup: Setup, total: int) -> bool:
    started = int(time.time() * 1000)
    say("[add] ▶ 7/%d Sign and trust the XCUITest helper" % total)
    team, base = os.environ.get("IBYTE_TEAM_ID", ""), os.environ.get("IBYTE_WDA_BUNDLE_ID", "")
    if not (team and base):
        msg = "signing settings missing on the Mac (IBYTE_TEAM_ID, IBYTE_WDA_BUNDLE_ID)"
        say("[add]   ✗ " + msg)
        setup.record("XCUITest helper", False, msg, started)
        return False
    state = signing.check(udid, team, base)
    say("[add]   %s" % state["message"])
    trust_deadline = [None]

    def on_untrusted():
        if trust_deadline[0] is None:
            trust_deadline[0] = time.time() + 120
            for line in signing.fix_lines("untrusted"):
                say("[add]   " + line)
            say("[add]   Waiting up to 2 minutes...")
        if time.time() >= trust_deadline[0]:
            return False
        time.sleep(10)
        return True

    if state["status"] in ("ok", "warn"):
        say("[add]   ✓ already signed; trust is confirmed when XCUITest starts below")
        setup.record("XCUITest helper", True, state["message"], started)
        return True
    ok = signing.resign(udid, team, base, say=lambda m: say("[add]   " + m.replace("[sign] ", "")),
                        on_untrusted=on_untrusted)
    after = signing.check(udid, team, base)
    setup.record("XCUITest helper", ok, after["message"] if ok else "XCUITest helper could not be signed or trusted",
                 started)
    return ok


def write_result(run_name, device, setup, status, error, extra=None):
    folder = os.path.join(RESULTS, run_name)
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, "result.json")
    try:
        with open(path) as f:
            record = json.load(f)              # the smoke run's result, if it ran
    except (OSError, ValueError):
        record = {"cases": []}
    cases = [setup.case(device["name"])] + [c for c in record.get("cases", []) if c.get("id") != "SETUP"]
    totals = {"cases": len(cases), "passed": 0, "failed": 0, "errored": 0, "skipped": 0}
    for c in cases:
        key = {"passed": "passed", "failed": "failed", "error": "errored", "skipped": "skipped"}.get(c.get("outcome"))
        if key:
            totals[key] += 1
    record.update({"run": run_name, "script": "add_phone", "project": None, "device": device,
                   "started_at": setup.started, "finished_at": int(time.time() * 1000),
                   "status": status, "error": error, "cases": cases, "totals": totals})
    record.update(extra or {})
    with open(path, "w") as f:
        json.dump(record, f, indent=2)


def main() -> int:
    p = argparse.ArgumentParser(description="Add a phone, step by step.")
    p.add_argument("--udid", required=True)
    p.add_argument("--name", required=True)
    p.add_argument("--run-name", required=True)
    p.add_argument("--server", default="http://127.0.0.1:4723")
    args = p.parse_args()
    for folder in (LOGS, RESULTS):
        os.makedirs(folder, exist_ok=True)
    sys.stdout = Tee(os.path.join(LOGS, args.run_name + ".log"))
    total = len(STEPS) + 2
    setup = Setup()
    say("[run] %s" % args.run_name)
    say("[add] Adding %s (%s)" % (args.name, args.udid))
    device = {"udid": args.udid, "name": args.name, "model": "", "ios": "", "wda_family": None}

    details = mac_steps(args.udid, setup)
    if details is None:
        write_result(args.run_name, device, setup, "failed", "Setup stopped: " + setup.checks[-1]["message"])
        return 1
    device.update(model=details.get("model") or details.get("product") or "", ios=details.get("ios") or "",
                  wda_family=devices.wda_family(details.get("ios") or ""))
    port = save_name(args.udid, args.name, setup, total)
    if not sign_step(args.udid, setup, total):
        write_result(args.run_name, device, setup, "failed", "Setup stopped: " + setup.checks[-1]["message"])
        return 1

    say("[add] ▶ Smoke run: settings_spike on %s (unlock, UI Automation, Auto-Lock, then 3 cases)" % args.name)
    smoke = subprocess.run(
        [sys.executable, "-m", "runner.run", SMOKE, "--bundle-id", "com.apple.Preferences",
         "--udid", args.udid, "--wda-port", str(port), "--server", args.server,
         "--run-name", args.run_name, "--project", "stock-apps"],
        cwd=ROOT, stdout=subprocess.DEVNULL, stderr=sys.stdout.handle)
    try:
        with open(os.path.join(RESULTS, args.run_name, "result.json")) as f:
            smoke_status = json.load(f).get("status")
    except (OSError, ValueError):
        smoke_status = "error"
    ok = smoke.returncode == 0 and smoke_status == "passed"
    started = int(time.time() * 1000)
    setup.record("Smoke run", ok, "settings_spike %s" % smoke_status, started)
    if ok:
        say("[add] ✓ %s is ready. It shows as ready on the Phones page." % args.name)
        write_result(args.run_name, device, setup, "passed", None)
        return 0
    say("[add] ✗ %s is not ready: the smoke run %s. See the cases below." % (args.name, smoke_status))
    write_result(args.run_name, device, setup, "failed", "The smoke run %s." % smoke_status)
    return 1


if __name__ == "__main__":
    sys.exit(main())
