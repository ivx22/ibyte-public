"""Device facts read from the host, plus the pure logic that judges them."""

from __future__ import annotations

import json

import glob
import os
import plistlib
import subprocess

MIN_IOS_MAJOR = 16
WDA_SPLIT_MAJOR = 17        # 16 and 17+ start WDA differently


# ---------------- pure logic, unit tested ----------------

def parse_version(version: str) -> tuple[int, ...]:
    """'16.3.1' -> (16, 3, 1)."""
    parts: list[int] = []
    for chunk in str(version or "").strip().split("."):
        if not chunk.isdigit():
            break
        parts.append(int(chunk))
    return tuple(parts)


def is_supported(version: str) -> bool:
    """True if iByte claims to drive this iOS version."""
    parsed = parse_version(version)
    return bool(parsed) and parsed[0] >= MIN_IOS_MAJOR


def wda_family(version: str) -> str:
    """Which of the two WDA start-up paths a version needs: 'legacy' or 'modern'."""
    parsed = parse_version(version)
    if not parsed:
        return "unknown"
    return "legacy" if parsed[0] < WDA_SPLIT_MAJOR else "modern"


def friendly_model(product: str, names: dict, asked: str | None = None) -> str:
    """'iPhone17,3' -> 'iPhone 16'."""
    return names.get(product or "") or asked or product or ""


_MODEL_NAMES: dict | None = None


def xcode_model_names() -> dict:
    """{model code: name} from the device types Xcode ships (one per model, updated with every Xcode)."""
    global _MODEL_NAMES
    if _MODEL_NAMES is None:
        found = {}
        dev = _run(["xcode-select", "-p"])
        roots = ["/Library/Developer/CoreSimulator/Profiles/DeviceTypes",
                 os.path.join(dev, "Platforms/iPhoneOS.platform/Library/Developer/CoreSimulator/"
                                   "Profiles/DeviceTypes") if dev else ""]
        for root in filter(None, roots):
            for bundle in glob.glob(os.path.join(root, "*.simdevicetype")):
                try:
                    with open(os.path.join(bundle, "Contents/Resources/profile.plist"), "rb") as f:
                        code = plistlib.load(f).get("modelIdentifier")
                except (OSError, ValueError, plistlib.InvalidFileException):
                    continue
                name = os.path.basename(bundle)[: -len(".simdevicetype")]
                if code and (code not in found or len(name) < len(found[code])):
                    found[code] = name          # "iPad Pro 11-inch (M4)" over "(M4) (16GB)"
        _MODEL_NAMES = found
    return _MODEL_NAMES


_ASKED: dict = {}


def asked_model_name(udid: str) -> str | None:
    """The phone's own marketing name, via devicectl."""
    if udid not in _ASKED:
        out = _run(["xcrun", "devicectl", "device", "info", "details", "--device", udid], timeout=20)
        line = next((l for l in out.splitlines() if "Marketing Name:" in l), "")
        _ASKED[udid] = line.split("Marketing Name:", 1)[1].strip() if line else None
    return _ASKED[udid]


def model_name(product: str, udid: str | None = None) -> str:
    names = xcode_model_names()
    if product in names or not udid:
        return friendly_model(product, names)
    return friendly_model(product, names, asked_model_name(udid))


# ---------------- host tooling, not pure ----------------

def _run(cmd: list[str], timeout: int = 10) -> str:
    try:
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return out.stdout.strip() if out.returncode == 0 else ""
    except (OSError, subprocess.SubprocessError):
        return ""


def connected_udids() -> list[str]:
    """UDIDs of phones attached by USB right now."""
    listing = _run(["idevice_id", "-l"])
    return [line.strip() for line in listing.splitlines() if line.strip()]


LOCAL_DEVICES = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "devices.local.json")


def saved_name(udid: str) -> str | None:
    """The name given on the dashboard (Add a phone), from devices.local.json."""
    try:
        with open(LOCAL_DEVICES) as handle:
            return (json.load(handle).get(udid) or {}).get("name")
    except (OSError, ValueError):
        return None


def device_facts(udid: str) -> dict:
    """What the host can see about one phone without starting a session."""
    version = _run(["ideviceinfo", "-u", udid, "-k", "ProductVersion"])
    own = _run(["ideviceinfo", "-u", udid, "-k", "DeviceName"])
    return {
        "udid": udid,
        "name": (saved_name(udid) or own) if own or version else own,
        "model": model_name(_run(["ideviceinfo", "-u", udid, "-k", "ProductType"]), udid),
        "ios": version,
        "supported": is_supported(version),
        "wda_family": wda_family(version),
    }


def survey() -> list[dict]:
    """Every attached phone, with the facts a run needs."""
    return [device_facts(udid) for udid in connected_udids()]


if __name__ == "__main__":
    found = survey()
    if not found:
        print("No phone attached by USB.")
    for device in found:
        print("{name}  {model}  iOS {ios}  udid={udid}  supported={supported}  wda={wda_family}"
              .format(**device))
