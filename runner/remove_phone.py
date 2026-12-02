"""Remove a phone from the dashboard, optionally taking it back to "never set up"."""

from __future__ import annotations

import argparse
import json
import os
import subprocess

from runner import devices
from runner.signing import runner_bundle

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LOCAL_DEVICES = os.path.join(ROOT, "devices.local.json")


def _cmd(cmd, timeout=60):
    try:
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return out.returncode == 0, (out.stdout + out.stderr).strip()
    except (OSError, subprocess.SubprocessError) as error:
        return False, str(error)


def remove(udid: str, helper: bool = False, unpair: bool = False) -> list[dict]:
    """Returns one {step, ok, message} per action, in order."""
    done = []
    try:
        with open(LOCAL_DEVICES) as f:
            local = json.load(f)
    except (OSError, ValueError):
        local = {}
    entry = local.pop(udid, None)
    with open(LOCAL_DEVICES, "w") as f:
        json.dump(local, f, indent=2)
    done.append({"step": "Name and port", "ok": True,
                 "message": "forgot \"%s\", port %s" % (entry["name"], entry.get("wda_port"))
                 if entry else "no saved name or port"})

    on_cable = udid in devices.connected_udids()
    if helper:
        bundle = runner_bundle(os.environ.get("IBYTE_WDA_BUNDLE_ID") or "com.facebook.WebDriverAgentRunner")
        if not on_cable:
            done.append({"step": "XCUITest helper", "ok": False, "message": "phone not on the cable; helper left installed"})
        else:
            ok, out = _cmd(["xcrun", "devicectl", "device", "uninstall", "app", "--device", udid, bundle])
            done.append({"step": "XCUITest helper", "ok": ok,
                         "message": "uninstalled from the phone" if ok else "could not uninstall: %s" % out[-200:]})
    if unpair:
        if not on_cable:
            done.append({"step": "Pairing", "ok": False, "message": "phone not on the cable; still paired"})
        else:
            ok, out = _cmd(["idevicepair", "-u", udid, "unpair"])
            done.append({"step": "Pairing", "ok": ok,
                         "message": "unpaired; the phone will ask to Trust this Mac again" if ok
                         else "could not unpair: %s" % out[-200:]})
    return done


def main() -> int:
    p = argparse.ArgumentParser(description="Remove a phone from the dashboard.")
    p.add_argument("--udid", required=True)
    p.add_argument("--helper", action="store_true", help="also uninstall the XCUITest helper app")
    p.add_argument("--unpair", action="store_true", help="also forget the USB pairing with this Mac")
    args = p.parse_args()
    results = remove(args.udid, args.helper, args.unpair)
    for r in results:
        print("%s %s: %s" % ("✓" if r["ok"] else "✗", r["step"], r["message"]))
    return 0 if all(r["ok"] for r in results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
