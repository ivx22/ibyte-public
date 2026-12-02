"""Run one script on one phone and write result.json."""

from __future__ import annotations

import argparse
import base64
import json
import os
import signal
import sys
import time
import traceback
from datetime import datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "core"))   # automator and testkit import each other by name

from bridge.appium_backend import AppiumBackend          # noqa: E402
from bridge.ios_bridge import IOSBridge                  # noqa: E402
from runner import devices                               # noqa: E402
from runner import preflight                             # noqa: E402

LOGS_DIR = os.path.join(ROOT, "logs")
FILES_DIR = os.path.join(ROOT, "files")
RESULTS_DIR = os.path.join(ROOT, "results")


class RunReport:
    """What `automator.report` has to be: recordCase(json) and saveArtifact(...)."""

    def __init__(self, run_name: str, script: str, device: dict, project: str | None = None):
        self.run_name = run_name
        self.started = int(time.time() * 1000)
        self.cases: list[dict] = []
        self.files_dir = os.path.join(FILES_DIR, run_name)
        self.result_dir = os.path.join(RESULTS_DIR, run_name)
        os.makedirs(self.files_dir, exist_ok=True)
        os.makedirs(self.result_dir, exist_ok=True)
        self.meta = {"run": run_name, "script": script, "project": project, "device": device}

    def recordCase(self, case_json: str) -> None:
        try:
            self.cases.append(json.loads(case_json))
        except (TypeError, ValueError):
            pass

    def saveArtifact(self, script: str, name: str, b64_data: str):
        """Returns the stored path, or None — testkit treats None as 'write failed'."""
        try:
            path = os.path.join(self.files_dir, os.path.basename(name))
            with open(path, "wb") as handle:
                handle.write(base64.b64decode(b64_data))
            return os.path.relpath(path, ROOT)
        except (OSError, ValueError, TypeError):
            return None

    def write(self, status: str, error: str | None = None) -> str:
        outcomes = [case.get("outcome") for case in self.cases]
        result = dict(self.meta)
        result.update({
            "started_at": self.started,
            "finished_at": int(time.time() * 1000),
            "status": status,
            "error": error,
            "totals": {
                "cases": len(self.cases),
                "passed": outcomes.count("passed"),
                "failed": outcomes.count("failed"),
                "errored": outcomes.count("error"),
                "skipped": outcomes.count("skipped"),
            },
            "cases": self.cases,
        })
        path = os.path.join(self.result_dir, "result.json")
        with open(path, "w") as handle:
            json.dump(result, handle, indent=2)
        return path


class Tee:
    """Run log on disk and on screen at once."""

    def __init__(self, path: str):
        self.handle = open(path, "a", buffering=1)
        self.stdout = sys.stdout

    def write(self, text):
        self.stdout.write(text)
        self.handle.write(text)

    def flush(self):
        self.stdout.flush()
        self.handle.flush()


def build_caps(device: dict, bundle_id: str, wda_port: int, team_id: str | None) -> dict:
    caps = {
        "platformName": "iOS",
        "appium:automationName": "XCUITest",
        "appium:udid": device["udid"],
        "appium:deviceName": device.get("name") or "iPhone",
        "appium:platformVersion": device.get("ios") or "",
        "appium:bundleId": bundle_id,
        "appium:noReset": False,
        "appium:newCommandTimeout": 3600,
        "appium:shouldTerminateApp": False,
        "appium:wdaLocalPort": wda_port,
        "appium:wdaConnectionTimeout": 120000,
        "appium:wdaLaunchTimeout": 180000,
        "appium:updatedWDABundleId": os.environ.get("IBYTE_WDA_BUNDLE_ID", ""),
    }
    if team_id:
        caps["appium:xcodeOrgId"] = team_id
        caps["appium:xcodeSigningId"] = "iPhone Developer"
    return {key: value for key, value in caps.items() if value != ""}


def _request_stop(signum, frame):
    """SIGTERM from the dashboard's Stop button."""
    automator = sys.modules.get("automator")
    if automator is not None and getattr(automator, "bridge", None) is not None:
        automator.last_stopped_session = automator.current_session
        print("[run] stop requested")
    else:
        raise SystemExit(143)


def main() -> int:
    parser = argparse.ArgumentParser(description="Run one script against one phone.")
    parser.add_argument("script", help="path to the script file to execute")
    parser.add_argument("--bundle-id", required=True, help="app the session attaches to")
    parser.add_argument("--udid", default=None, help="which phone (default: the first attached)")
    parser.add_argument("--wda-port", type=int, default=8100)
    parser.add_argument("--team-id", default=os.environ.get("IBYTE_TEAM_ID"))
    parser.add_argument("--server", default="http://127.0.0.1:4723")
    parser.add_argument("--keep-app-state", action="store_true",
                        help="resume the app where the last run left it")
    parser.add_argument("--fast", action="store_true",
                        help="apply the WDA snapshot settings that cut tree-read time")
    parser.add_argument("--show-xcode-log", action="store_true",
                        help="send the WDA build log to the Appium server log")
    parser.add_argument("--run-name", default=None,
                        help="name for this run (the dashboard picks it so it can follow the log)")
    parser.add_argument("--project", default=None, help="project id, recorded in result.json")
    parser.add_argument("--skip-autolock", action="store_true",
                        help="do not check or set Auto-Lock before the script")
    args = parser.parse_args()
    signal.signal(signal.SIGTERM, _request_stop)

    script_path = os.path.abspath(args.script)
    if not os.path.isfile(script_path):
        raise SystemExit("No such script: %s" % script_path)

    script_name = os.path.splitext(os.path.basename(script_path))[0]
    run_name = args.run_name or "%s_%s" % (script_name, datetime.now().strftime("%Y-%m-%d_%H-%M-%S"))
    for folder in (LOGS_DIR, FILES_DIR, RESULTS_DIR):
        os.makedirs(folder, exist_ok=True)

    sys.stdout = Tee(os.path.join(LOGS_DIR, run_name + ".log"))
    print("[run] %s" % run_name)
    from runner import settings as user_settings
    prefs = user_settings.load()                    # the dashboard's Settings page
    wait = prefs["phone_wait_min"] * 60
    try:
        device = preflight.wait_for_phone(args.udid, timeout=wait)
        preflight.check_signing(device["udid"])
    except preflight.PreflightFailed as why:
        print("[preflight] ✗ %s" % why)
        raise SystemExit(str(why))
    if not device["supported"]:
        raise SystemExit("iOS %s is below the supported floor (%d)."
                         % (device["ios"] or "unknown", devices.MIN_IOS_MAJOR))
    print("[run] device %s  iOS %s  wda=%s" % (device["name"], device["ios"], device["wda_family"]))

    backend = None
    report = None
    status, error = "error", None
    try:
        caps = build_caps(device, args.bundle_id, args.wda_port, args.team_id)
        if args.keep_app_state or not prefs["relaunch_app"]:
            caps["appium:noReset"] = True
        if args.fast:
            caps["appium:settings[waitForIdleTimeout]"] = 0
            caps["appium:settings[customSnapshotTimeout]"] = 15
        if args.show_xcode_log:
            caps["appium:showXcodeLog"] = True
        print("[run] connecting to %s" % args.server)
        backend = preflight.connect_with_permission(
            lambda: AppiumBackend.connect(caps, args.server), device["udid"], timeout=wait)
        print("[run] session up")

        import automator
        import testkit

        report = RunReport(run_name, script_name, device, args.project)
        automator.bridge = IOSBridge(backend)
        automator.report = report
        automator.scripts_dir = os.path.dirname(script_path)
        automator.files_dir = report.files_dir
        automator.run_name = run_name
        automator.current_session = 1
        automator._prepare_run(script_path, os.path.dirname(script_path))
        testkit._begin(1, script_name)
        if prefs["screenshots"] == "off":
            automator.set_step_screenshots(False)       # failures are still captured
        elif prefs["screenshots"] == "normal":
            automator.set_screenshot_level("normal")

        ready = True
        if not args.skip_autolock and prefs["autolock_check"]:
            with automator.test_case("PREFLIGHT", "Phone ready: Auto-Lock is Never"):
                preflight.ensure_autolock_never(
                    automator, args.bundle_id,
                    close_settings=lambda: backend.terminate_app("com.apple.Preferences"))
            ready = not any(c.get("outcome") in ("failed", "error") for c in report.cases)
            if not ready:
                print("[preflight] ✗ the phone is not ready; the script was not started")

        globals_for_script = {"__name__": "__main__", "__file__": script_path}
        try:
            if not ready:
                raise preflight.PreflightFailed("Auto-Lock could not be set to Never")
            with open(script_path) as handle:
                code = compile(handle.read(), script_path, "exec")
            exec(code, globals_for_script)
            status = "passed"
        except automator.ScriptStopped:
            status = "stopped"
        except preflight.PreflightFailed as why:
            status, error = "error", "Preflight: %s" % why
        except Exception:
            status = "error"
            error = traceback.format_exc()
            print(error)
        finally:
            testkit._end()
    except SystemExit:
        raise
    except preflight.PreflightFailed as why:
        error = "Preflight: %s" % why
        print("[preflight] ✗ %s" % why)
    except Exception:
        error = traceback.format_exc()
        print(error)
        from runner.signing import xcode_failure_hint
        hint = xcode_failure_hint(error)
        if hint:
            print("[preflight] ✗ %s" % hint)
            error = "%s\n\n%s" % (hint, error)
    finally:
        if backend:
            backend.quit()
        if report:
            if status == "passed" and report.cases:
                bad = [c for c in report.cases if c.get("outcome") in ("failed", "error")]
                status = "failed" if bad else "passed"
            path = report.write(status, error)
            print("[run] %s -> %s" % (status, path))
    return 0 if status == "passed" else 1


if __name__ == "__main__":
    sys.exit(main())
