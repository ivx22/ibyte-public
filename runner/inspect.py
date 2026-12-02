"""Inspector session for one phone, driven by the dashboard."""

from __future__ import annotations

import argparse
import json
import os
import signal
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from bridge.appium_backend import AppiumBackend
from bridge.ios_bridge import IOSBridge
from runner import preflight
from runner import settings as user_settings
from runner.inspect_snippets import action_line, annotate, tap_line
from runner.run import build_caps

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RECORDINGS = os.path.join(ROOT, "files", "inspect")


def say(line: str) -> None:
    print(line, flush=True)


class Inspector:
    def __init__(self, backend, bridge):
        self.backend, self.bridge = backend, bridge
        self.lock = threading.Lock()                # one phone command at a time
        self.last_used = time.time()
        self.tree, self.size = None, (0, 0)         # the last screen read, for recording taps
        self.recording_since = None
        self.wait_ms = user_settings.load()["recorder_wait_sec"] * 1000

    def snap(self) -> dict:
        started = time.time()
        self.bridge._acted()                        # always read the screen as it is now
        tree = json.loads(self.bridge.dumpTree()).get("root")
        size = [int(v) for v in (self.bridge.getScreenSize() or "0,0").split(",")]
        shot = self.bridge.takeScreenshot()
        self.tree, self.size = tree, tuple(size)
        locked = None
        try:
            locked = self.backend.is_locked()
        except Exception:
            pass
        return {"app": self.bridge.getCurrentPackage(), "size": size,
                "screenshot": shot if isinstance(shot, str) else None, "locked": locked,
                "recording_since": self.recording_since,
                "tree": annotate(tree), "read_ms": int((time.time() - started) * 1000)}

    def act(self, what: str, body: dict) -> dict:
        """Do one action."""
        b, line, extra = self.bridge, None, {}
        if what == "tap":
            x, y = float(body["x"]), float(body["y"])
            line = tap_line(self.tree, x, y, self.wait_ms)   # named from the screen the tester saw
            ok = b.click(x, y)
        elif what in ("scroll", "home", "launch", "type"):
            line = action_line(what, body)
            ok = {"scroll": lambda: b.scroll(body.get("direction", "down")), "home": b.pressHome,
                  "launch": lambda: b.launchApp(body["bundle"]),
                  "type": lambda: b.inputText(body.get("text", ""), True)}[what]()
        elif what in ("lock", "unlock"):
            getattr(self.backend, what)()
            ok = True
        elif what == "record_start":
            self.backend.start_recording(1800)
            self.recording_since = int(time.time() * 1000)
            ok = True
        elif what == "record_stop":
            video = self.backend.stop_recording()
            self.recording_since = None
            os.makedirs(RECORDINGS, exist_ok=True)
            name = "screen_%s.mp4" % time.strftime("%Y-%m-%d_%H-%M-%S")
            with open(os.path.join(RECORDINGS, name), "wb") as handle:
                handle.write(video)
            extra = {"file": "files/inspect/" + name, "bytes": len(video)}
            ok = bool(video)
        else:
            raise KeyError(what)
        self.bridge._acted()
        return dict(extra, ok=bool(ok), line=line)


def serve(inspector: Inspector, port: int) -> ThreadingHTTPServer:
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):               # keep the log for what matters
            pass

        def reply(self, code: int, data) -> None:
            raw = json.dumps(data, ensure_ascii=False).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self):
            inspector.last_used = time.time()
            if self.path == "/health":
                return self.reply(200, {"ok": True})
            if self.path == "/snap":
                with inspector.lock:
                    try:
                        return self.reply(200, inspector.snap())
                    except Exception as error:
                        say("[inspect] ✗ reading the screen failed: %s" % error)
                        return self.reply(502, {"detail": "Could not read the screen: %s" % error})
            self.reply(404, {"detail": "unknown"})

        def do_POST(self):
            inspector.last_used = time.time()
            length = int(self.headers.get("Content-Length") or 0)
            try:
                body = json.loads(self.rfile.read(length) or b"{}")
            except ValueError:
                body = {}
            what = self.path.strip("/")
            with inspector.lock:
                try:
                    result = inspector.act(what, body)
                except KeyError:
                    return self.reply(404, {"detail": "unknown action"})
                except Exception as error:
                    say("[inspect] ✗ %s: %s" % (what, str(error).splitlines()[0][:200]))
                    return self.reply(502, {"detail": str(error).splitlines()[0][:300]})
            say("[inspect] %s %s %s" % ("✓" if result["ok"] else "✗", what, json.dumps(body, ensure_ascii=False)))
            self.reply(200, result)

    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def main() -> int:
    p = argparse.ArgumentParser(description="Inspector session for one phone.")
    p.add_argument("--udid", required=True)
    p.add_argument("--wda-port", type=int, required=True)
    p.add_argument("--port", type=int, required=True, help="local port the dashboard talks to")
    p.add_argument("--server", default="http://127.0.0.1:4723")
    p.add_argument("--team-id", default=os.environ.get("IBYTE_TEAM_ID"))
    args = p.parse_args()

    backend = None

    def stop(*_):
        say("[inspect] closing the session")
        if backend is not None:
            try:
                backend.quit()
            except Exception:
                pass
        os._exit(0)

    signal.signal(signal.SIGTERM, stop)
    try:
        device = preflight.wait_for_phone(args.udid)
        preflight.check_signing(device["udid"])
    except preflight.PreflightFailed as why:
        say("[preflight] ✗ %s" % why)
        return 1
    caps = build_caps(device, "", args.wda_port, args.team_id)   # no app: inspect what is on screen
    caps["appium:noReset"] = True
    caps["appium:mjpegServerPort"] = args.wda_port + 1000   # screen recording stream; one per phone
    say("[inspect] connecting to %s" % args.server)
    try:
        backend = preflight.connect_with_permission(lambda: AppiumBackend.connect(caps, args.server), device["udid"])
    except Exception as error:
        say("[inspect] ✗ could not start XCUITest: %s" % str(error).splitlines()[0][:300])
        return 1
    inspector = Inspector(backend, IOSBridge(backend))
    serve(inspector, args.port)
    say("[inspect] ✓ ready on %s" % device.get("name"))
    idle = user_settings.load()["inspector_idle_min"] * 60
    while time.time() - inspector.last_used < idle:
        time.sleep(5)
    say("[inspect] idle for %d minutes; closing so the phone is free" % (idle // 60))
    stop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
