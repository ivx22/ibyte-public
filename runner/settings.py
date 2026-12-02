"""Dashboard settings: the handful of knobs a tester actually changes."""

from __future__ import annotations

import json
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PATH = os.path.join(ROOT, "settings.local.json")

SCHEMA = [
    {"key": "autolock_check", "group": "Before each run", "type": "bool", "default": True,
     "label": "Check that Auto-Lock is Never",
     "help": "Opens Settings before the script and sets Auto-Lock to Never if needed, so the phone cannot lock mid-run."},
    {"key": "relaunch_app", "group": "Before each run", "type": "bool", "default": True,
     "label": "Start the app fresh",
     "help": "Close and reopen the app when a run starts, so every run begins on its first screen. "
             "Off: the run starts wherever the app is."},
    {"key": "phone_wait_min", "group": "Before each run", "type": "int", "min": 1, "max": 15, "default": 2,
     "label": "Wait for the tester (minutes)",
     "help": "How long a run waits for you to plug the phone in, unlock it or enter the UI Automation passcode."},
    {"key": "screenshots", "group": "Reports", "type": "choice", "default": "every",
     "choices": [["every", "Every step"], ["normal", "Only the steps that matter"], ["off", "Only failures"]],
     "label": "Step screenshots",
     "help": "Fewer screenshots make runs a little faster and reports smaller. Failures are always captured."},
    {"key": "inspector_idle_min", "group": "Inspector", "type": "int", "min": 5, "max": 120, "default": 15,
     "label": "Close the inspector after (idle minutes)",
     "help": "Frees the phone for runs when the inspector is left open."},
    {"key": "recorder_wait_sec", "group": "Inspector", "type": "int", "min": 0, "max": 60, "default": 5,
     "label": "Recorded taps wait up to (seconds)",
     "help": "Each recorded tap waits this long for its element, so the script survives slow screens. 0: no wait."},
    {"key": "appium_url", "group": "Connection", "type": "url", "default": "http://127.0.0.1:4723",
     "label": "Appium server",
     "help": "Where runs and the inspector reach Appium. The dashboard starts it here if nothing answers."},
    {"key": "team_id", "group": "Signing", "type": "text", "default": "", "pattern": r"^[A-Z0-9]{10}$",
     "label": "Apple team ID",
     "help": "Ten letters and digits, from developer.apple.com > Membership. Empty: use tools/ibyte.local.env."},
    {"key": "wda_bundle_id", "group": "Signing", "type": "text", "default": "", "pattern": r"^[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)+$",
     "label": "XCUITest helper bundle ID",
     "help": "Must be unique to your team, e.g. com.yourname.WebDriverAgentRunner. Empty: use tools/ibyte.local.env."},
]
DEFAULTS = {item["key"]: item["default"] for item in SCHEMA}
ENV = {"team_id": "IBYTE_TEAM_ID", "wda_bundle_id": "IBYTE_WDA_BUNDLE_ID"}


def validate(values: dict) -> tuple[dict, dict]:
    """values from the page -> (clean values, {key: problem})."""
    clean, errors = {}, {}
    for item in SCHEMA:
        key = item["key"]
        if key not in values:
            continue
        raw, kind = values[key], item["type"]
        if kind == "bool":
            if not isinstance(raw, bool):
                errors[key] = "must be on or off"
            else:
                clean[key] = raw
        elif kind == "int":
            try:
                number = int(raw)
            except (TypeError, ValueError):
                errors[key] = "must be a whole number"
                continue
            if not item["min"] <= number <= item["max"]:
                errors[key] = "must be between %d and %d" % (item["min"], item["max"])
            else:
                clean[key] = number
        elif kind == "choice":
            if raw not in [c[0] for c in item["choices"]]:
                errors[key] = "is not one of the choices"
            else:
                clean[key] = raw
        elif kind == "url":
            text = str(raw).strip().rstrip("/")
            if not re.match(r"^https?://[^\s/:]+(:\d{2,5})?$", text):
                errors[key] = "must look like http://127.0.0.1:4723"
            else:
                clean[key] = text
        else:
            text = str(raw).strip()
            if text and not re.match(item["pattern"], text):
                errors[key] = "does not look right"
            else:
                clean[key] = text
    return clean, errors


def load() -> dict:
    """Saved values over the defaults."""
    try:
        with open(PATH) as handle:
            saved, _ = validate(json.load(handle))
    except (OSError, ValueError):
        saved = {}
    values = dict(DEFAULTS, **saved)
    for key, env in ENV.items():
        if not values[key]:
            values[key] = os.environ.get(env, "")
    return values


def save(values: dict) -> tuple[dict, dict]:
    """Validate and store."""
    clean, errors = validate(values)
    if errors:
        return load(), errors
    try:
        with open(PATH) as handle:
            current = json.load(handle)
    except (OSError, ValueError):
        current = {}
    current.update(clean)
    with open(PATH, "w") as handle:
        json.dump(current, handle, indent=2)
    return load(), {}


def apply_env(values: dict) -> None:
    """Signing for the processes the dashboard starts (they read the environment)."""
    for key, env in ENV.items():
        if values.get(key):
            os.environ[env] = values[key]
