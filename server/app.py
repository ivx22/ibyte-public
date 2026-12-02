"""Dashboard server: serves web/ and the /api the dashboard calls."""

from __future__ import annotations

import glob
import json
import os
import re
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime

from fastapi import FastAPI, HTTPException
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from runner import devices as host_devices
from runner import signing
from runner.readiness import assign_ports, classify, parse_xcode_udids
from runner.run_queue import next_runs, runs_ahead

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LOGS = os.path.join(ROOT, "logs")
RESULTS = os.path.join(ROOT, "results")
FILES = os.path.join(ROOT, "files")
WEB = os.path.join(ROOT, "web")
LOCAL_DEVICES = os.path.join(ROOT, "devices.local.json")
from runner import settings as user_settings

user_settings.apply_env(user_settings.load())


def appium_url() -> str:
    """From the Settings page; IBYTE_APPIUM still wins when set (scripts, CI)."""
    return os.environ.get("IBYTE_APPIUM") or user_settings.load()["appium_url"]
STOP_GRACE_SEC = 20
for folder in (LOGS, RESULTS, FILES):
    os.makedirs(folder, exist_ok=True)

app = FastAPI(title="iByte", docs_url="/api/docs", openapi_url="/api/openapi.json")


@app.middleware("http")
async def no_stale_pages(request, call_next):
    """The dashboard changes often; make the browser re-check its files every load."""
    response = await call_next(request)
    if not request.url.path.startswith(("/api/", "/files/")):
        response.headers["Cache-Control"] = "no-cache"
    return response
_lock = threading.Lock()
_active: dict[str, dict] = {}
_appium_proc = None
_device_cache = {"at": 0.0, "list": []}
_slow_cache = {"at": 0.0, "xcode": None, "signing": {}}   # facts that take seconds to read
SLOW_TTL = 300
_inspectors: dict[str, dict] = {}      # udid -> {proc, port, log, started_at}
_queue: list[dict] = []


# ---------------------------------------------------------------- projects and scripts

CASE_RE = re.compile(r"""test_case\(\s*["']([^"']+)["']\s*,\s*["']([^"']*)["']""")


def _script_entry(path: str, meta: dict) -> dict:
    with open(path) as handle:
        src = handle.read()
    name = os.path.splitext(os.path.basename(path))[0]
    doc = re.match(r'\s*"""(.*?)(\n|""")', src)
    return {
        "path": os.path.relpath(path, ROOT),
        "name": name,
        "title": meta.get("title") or (doc.group(1).strip() if doc else name),
        "est_sec": meta.get("est_sec", 60),
        "cases": [{"id": cid, "name": cname} for cid, cname in CASE_RE.findall(src)],
        "source": src,
    }


def load_projects() -> list[dict]:
    """scripts/ plus every projects/<app>/ that has a project.json."""
    found = []
    for folder in [os.path.join(ROOT, "scripts")] + sorted(glob.glob(os.path.join(ROOT, "projects", "*"))):
        config_path = os.path.join(folder, "project.json")
        if not os.path.isfile(config_path):
            continue
        with open(config_path) as handle:
            config = json.load(handle)
        listed = config.get("scripts")
        if listed:
            paths = [(os.path.join(folder, f), meta) for f, meta in listed.items()]
        else:
            paths = [(p, {}) for p in sorted(glob.glob(os.path.join(folder, "*.py")))
                     if "test_case(" in open(p).read()]
        found.append({
            "id": config.get("id") or os.path.basename(folder),
            "name": config.get("name") or os.path.basename(folder),
            "app": config["app"],
            "note": config.get("note", ""),
            "scripts": [_script_entry(p, meta) for p, meta in paths if os.path.isfile(p)],
        })
    return found


def find_script(path: str):
    for project in load_projects():
        for script in project["scripts"]:
            if script["path"] == path:
                return project, script
    return None, None


# ---------------------------------------------------------------- phones

def _local_devices() -> dict:
    """devices.local.json (git-ignored): {udid: {"name": ..., "wda_port": ...}}."""
    try:
        with open(LOCAL_DEVICES) as handle:
            return json.load(handle)
    except (OSError, ValueError):
        return {}


def _busy_run(udid: str):
    with _lock:
        for name, run in _active.items():
            if run["device"]["udid"] == udid and run["proc"].poll() is None:
                return name
        ins = _inspectors.get(udid)
        if ins and ins["proc"].poll() is None:
            return "inspector"
    return None


def _busy_udids() -> set[str]:
    """Phones a run or an inspector is using right now."""
    busy = {r["device"]["udid"] for r in _active.values() if r["proc"].poll() is None}
    return busy | {u for u, i in _inspectors.items() if i["proc"].poll() is None}


def _xcode_udids() -> set[str] | None:
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "list.json")
        try:
            subprocess.run(["xcrun", "devicectl", "list", "devices", "--json-output", path],
                           capture_output=True, timeout=30)
            with open(path) as handle:
                return parse_xcode_udids(json.load(handle))
        except (OSError, ValueError, subprocess.SubprocessError):
            return None


def _slow_facts(udids: list[str], deep: bool) -> dict:
    """Xcode support and signing per phone."""
    stale = deep or time.time() - _slow_cache["at"] > SLOW_TTL
    missing = [u for u in udids if u not in _slow_cache["signing"]]
    if stale or missing:
        if stale or _slow_cache["xcode"] is None:
            _slow_cache["xcode"] = _xcode_udids()
        for udid in (udids if stale else missing):
            if not _busy_run(udid):
                _slow_cache["signing"][udid] = signing.check(udid)
        if stale:
            _slow_cache["at"] = time.time()
    return _slow_cache


def _xcode_version() -> str:
    if "xcode_version" not in _slow_cache:
        try:
            out = subprocess.run(["xcodebuild", "-version"], capture_output=True, text=True, timeout=20).stdout
            _slow_cache["xcode_version"] = out.split("\n")[0].replace("Xcode ", "")
        except (OSError, subprocess.SubprocessError):
            _slow_cache["xcode_version"] = ""
    return _slow_cache["xcode_version"]


def device_list(fresh: bool = False, deep: bool = False) -> list[dict]:
    if fresh or deep or time.time() - _device_cache["at"] > 3:
        _device_cache["list"] = host_devices.survey()
        _device_cache["at"] = time.time()
    slow = _slow_facts([f["udid"] for f in _device_cache["list"] if f.get("ios")], deep)
    local = _local_devices()
    attached = {facts["udid"]: facts for facts in _device_cache["list"]}
    udids = sorted(set(attached) | set(local))
    ports = assign_ports(udids, {u: v["wda_port"] for u, v in local.items() if v.get("wda_port")})
    out = []
    for udid in udids:
        facts = attached.get(udid)
        mine = local.get(udid, {})
        if facts is None:
            verdict = {"status": "blocked", "blocker": "Not plugged in",
                       "fix": "Connect the phone to the hub with a data cable, unlock it. Then press Re-check."}
            facts = {"name": "", "model": "", "ios": "", "wda_family": None}
        else:
            seen = slow["xcode"]
            facts = dict(facts, signing=slow["signing"].get(udid), xcode=_xcode_version(),
                         xcode_supported=None if seen is None or not facts.get("ios") else udid in seen)
            verdict = classify(facts)
        item = {
            "udid": udid,
            "name": mine.get("name") or facts.get("name") or "Unknown phone",
            "model": facts.get("model") or "—",
            "ios": facts.get("ios") or "not read yet",
            "wda_family": facts.get("wda_family") if facts.get("ios") else None,
            "wda_port": ports[udid],
            "signing": (facts.get("signing") or {}).get("message"),
            "signing_status": (facts.get("signing") or {}).get("status"),
            "queued": sum(1 for q in _queue if q["udid"] == udid),
        }
        item.update(verdict)
        item.setdefault("resign", False)
        run = _busy_run(udid)
        if run:
            item.update(status="busy", run=run)
        out.append(item)
    return out


# ---------------------------------------------------------------- runs

def _read_json(path: str):
    try:
        with open(path) as handle:
            return json.load(handle)
    except (OSError, ValueError):
        return None


def _log_lines(name: str) -> list[str]:
    try:
        with open(os.path.join(LOGS, name + ".log"), errors="replace") as handle:
            return handle.read().splitlines()
    except OSError:
        return []


def _project_of(script: str) -> str | None:
    for project in load_projects():
        if any(s["name"] == script for s in project["scripts"]):
            return project["id"]
    return None


def _finish_without_result(name: str, run: dict) -> dict:
    """The process ended but wrote no result.json (killed, or failed before a session)."""
    tail = [line for line in _log_lines(name)[-8:] if line.strip()]
    record = {
        "run": name, "script": run["script"], "project": run["project"], "device": run["device"],
        "started_at": run["started_at"], "finished_at": int(time.time() * 1000),
        "status": "stopped" if run["stopping"] else "error",
        "error": None if run["stopping"] else ("\n".join(tail) or "The run ended before it started a session."),
        "totals": {"cases": 0, "passed": 0, "failed": 0, "errored": 0, "skipped": 0}, "cases": [],
    }
    os.makedirs(os.path.join(RESULTS, name), exist_ok=True)
    with open(os.path.join(RESULTS, name, "result.json"), "w") as handle:
        json.dump(record, handle, indent=2)
    return record


def _queued_record(item: dict) -> dict:
    with _lock:
        busy = _busy_udids()
    return {"run": item["run"], "script": item["script"], "project": item["project"], "device": item["device"],
            "started_at": item["queued_at"], "finished_at": None, "status": "queued", "error": None,
            "totals": {"cases": 0, "passed": 0, "failed": 0, "errored": 0, "skipped": 0}, "cases": [],
            "expected_cases": item["expected_cases"], "ahead": runs_ahead(_queue, item["run"], busy)}


def run_record(name: str) -> dict | None:
    with _lock:
        waiting = next((q for q in _queue if q["run"] == name), None)
    if waiting:
        return _queued_record(waiting)
    with _lock:
        run = _active.get(name)
    if run is not None:
        if run["proc"].poll() is None:
            return {"run": name, "script": run["script"], "project": run["project"], "device": run["device"],
                    "started_at": run["started_at"], "finished_at": None, "status": "running", "error": None,
                    "totals": {"cases": 0, "passed": 0, "failed": 0, "errored": 0, "skipped": 0},
                    "cases": [], "expected_cases": run["expected_cases"]}
        record = _read_json(os.path.join(RESULTS, name, "result.json")) or _finish_without_result(name, run)
        with _lock:
            _active.pop(name, None)
    else:
        record = _read_json(os.path.join(RESULTS, name, "result.json"))
        if record is None:
            return None
    record.setdefault("run", name)
    record["project"] = record.get("project") or _project_of(record.get("script", ""))
    record.setdefault("device", {"udid": "", "name": "unknown", "ios": ""})
    return record


def all_runs() -> list[dict]:
    names = {os.path.basename(os.path.dirname(p)) for p in glob.glob(os.path.join(RESULTS, "*", "result.json"))}
    with _lock:
        names |= set(_active) | {q["run"] for q in _queue}
    records = [r for r in (run_record(n) for n in names) if r]
    records.sort(key=lambda r: r.get("started_at") or 0, reverse=True)
    return records


def ensure_appium() -> None:
    """Start an Appium server if none answers."""
    global _appium_proc
    def up():
        try:
            with urllib.request.urlopen(appium_url() + "/status", timeout=2) as reply:
                return reply.status == 200
        except OSError:
            return False
    if up():
        return
    port = appium_url().rsplit(":", 1)[-1]
    try:
        _appium_proc = subprocess.Popen(["appium", "--port", port, "--log-no-colors"],
                                        stdout=open(os.path.join(LOGS, "appium.log"), "a"),
                                        stderr=subprocess.STDOUT, start_new_session=True)
    except OSError:
        raise HTTPException(503, "Appium is not installed on this Mac.")
    for _ in range(60):
        if up():
            return
        time.sleep(0.5)
    raise HTTPException(503, "Appium did not start. See logs/appium.log.")


# ---------------------------------------------------------------- API

class StartRun(BaseModel):
    script: str
    device: str


@app.get("/api/health")
def health():
    return {"live": True, "host": socket.gethostname()}


@app.get("/api/projects")
def api_projects():
    return load_projects()


@app.get("/api/devices")
def api_devices(fresh: bool = False):
    """fresh=1 scans the cable now and reads signing and Xcode support again."""
    return device_list(fresh=fresh, deep=fresh)


@app.post("/api/devices/{udid}/check")
def api_recheck(udid: str):
    for item in device_list(fresh=True, deep=True):
        if item["udid"] == udid:
            return item
    raise HTTPException(404, "That phone is not attached.")


@app.get("/api/runs")
def api_runs(status: str = "", script: str = "", device: str = "", project: str = ""):
    return [{k: v for k, v in r.items() if k != "cases"} | {"cases": []} for r in all_runs()
            if (not status or r.get("status") == status) and (not script or r.get("script") == script)
            and (not device or r["device"].get("udid") == device) and (not project or r.get("project") == project)]


@app.get("/api/runs/{name}")
def api_run(name: str):
    record = run_record(name)
    if record is None:
        raise HTTPException(404, "No such run.")
    record["log"] = _log_lines(name)
    return record


@app.get("/api/runs/{name}/log")
def api_log(name: str, since: int = 0):
    record = run_record(name)
    if record is None:
        raise HTTPException(404, "No such run.")
    lines = _log_lines(name)
    return {"lines": lines[since:], "next": len(lines), "status": record["status"], "ahead": record.get("ahead")}


@app.post("/api/runs")
def api_start(body: StartRun):
    project, script = find_script(body.script)
    if not script:
        raise HTTPException(404, "Unknown script.")
    phone = next((d for d in device_list(fresh=True) if d["udid"] == body.device), None)
    if phone is None:
        raise HTTPException(404, "That phone is not attached.")
    if phone["status"] not in ("ready", "busy"):
        raise HTTPException(409, "%s is not ready: %s" % (phone["name"], phone["blocker"]))
    name = "%s_%s" % (script["name"], datetime.now().strftime("%Y-%m-%d_%H-%M-%S"))
    with _lock:
        while any(q["run"] == name for q in _queue) or name in _active:
            name += "_"
    if phone["status"] == "busy" or any(q["udid"] == phone["udid"] for q in _queue):
        device = {k: phone[k] for k in ("udid", "name", "model", "ios", "wda_family")}
        with _lock:
            _queue.append({"run": name, "udid": phone["udid"], "script_path": script["path"],
                           "script": script["name"], "project": project["id"], "device": device,
                           "queued_at": int(time.time() * 1000), "expected_cases": len(script["cases"])})
        return {"run": name, "queued": True, "ahead": run_record(name)["ahead"]}
    _launch(name, project, script, phone)
    return {"run": name}


def _launch(name: str, project: dict, script: dict, phone: dict) -> None:
    ensure_appium()
    log = open(os.path.join(LOGS, name + ".log"), "a")
    proc = subprocess.Popen(
        [sys.executable, "-m", "runner.run", os.path.join(ROOT, script["path"]),
         "--bundle-id", project["app"], "--udid", phone["udid"], "--wda-port", str(phone["wda_port"]),
         "--server", appium_url(), "--run-name", name, "--project", project["id"]],
        cwd=ROOT, stdout=subprocess.DEVNULL, stderr=log, start_new_session=True)
    device = {k: phone[k] for k in ("udid", "name", "model", "ios", "wda_family")}
    with _lock:
        _active[name] = {"proc": proc, "script": script["name"], "project": project["id"], "device": device,
                         "started_at": int(time.time() * 1000), "stopping": False,
                         "expected_cases": len(script["cases"])}


def _give_up_queued(item: dict, status: str, error: str | None) -> None:
    """A queued run that never started still gets a result, so it shows in the history."""
    now = int(time.time() * 1000)
    record = {"run": item["run"], "script": item["script"], "project": item["project"], "device": item["device"],
              "started_at": item["queued_at"], "finished_at": now, "status": status, "error": error,
              "totals": {"cases": 0, "passed": 0, "failed": 0, "errored": 0, "skipped": 0}, "cases": []}
    os.makedirs(os.path.join(RESULTS, item["run"]), exist_ok=True)
    with open(os.path.join(RESULTS, item["run"], "result.json"), "w") as handle:
        json.dump(record, handle, indent=2)
    with open(os.path.join(LOGS, item["run"] + ".log"), "a") as handle:
        handle.write("[queue] %s\n" % (error or "removed from the queue before it started"))


def _dispatch_once() -> None:
    with _lock:
        busy = _busy_udids()
        due = next_runs(_queue, busy)
        for item in due:
            _queue.remove(item)
    for item in due:
        project, script = find_script(item["script_path"])
        phone = next((d for d in device_list(fresh=True) if d["udid"] == item["udid"]), None)
        if not script:
            _give_up_queued(item, "error", "The script was removed while the run waited.")
        elif phone is None or phone["status"] != "ready":
            why = phone["blocker"] if phone else "not plugged in"
            _give_up_queued(item, "error", "Its turn came but %s was not ready: %s" % (item["device"]["name"], why))
        else:
            try:
                _launch(item["run"], project, script, phone)
            except HTTPException as error:
                _give_up_queued(item, "error", error.detail)


def _dispatcher() -> None:
    while True:
        time.sleep(1)
        try:
            for name in [n for n, r in list(_active.items()) if r["proc"].poll() is not None]:
                run_record(name)           # writes the result if missing and frees the phone
            if _queue:
                _dispatch_once()
        except Exception as error:         # never let the queue thread die
            print("[queue] %s" % error, file=sys.stderr)


threading.Thread(target=_dispatcher, daemon=True, name="run-queue").start()


class AddPhone(BaseModel):
    name: str


@app.post("/api/devices/{udid}/add")
def api_add_phone(udid: str, body: AddPhone):
    """Start the add-a-phone setup (runner/add_phone.py) as a run the dashboard follows."""
    name = " ".join(body.name.split())[:40]
    if not name:
        raise HTTPException(400, "Give the phone a name.")
    if udid not in host_devices.connected_udids():
        raise HTTPException(404, "That phone is not on a cable to this Mac.")
    if _busy_run(udid):
        raise HTTPException(409, "That phone is busy with a run.")
    ensure_appium()
    run = "add_phone_%s" % datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    log = open(os.path.join(LOGS, run + ".log"), "a")
    proc = subprocess.Popen(
        [sys.executable, "-m", "runner.add_phone", "--udid", udid, "--name", name,
         "--run-name", run, "--server", appium_url()],
        cwd=ROOT, stdout=subprocess.DEVNULL, stderr=log, start_new_session=True)
    with _lock:
        _active[run] = {"proc": proc, "script": "add_phone", "project": None,
                        "device": {"udid": udid, "name": name, "model": "", "ios": "", "wda_family": None},
                        "started_at": int(time.time() * 1000), "stopping": False, "expected_cases": 4}
    _device_cache["at"] = 0.0
    _slow_cache["signing"].pop(udid, None)
    return {"run": run}


class RemovePhone(BaseModel):
    helper: bool = False
    unpair: bool = False


@app.post("/api/devices/{udid}/remove")
def api_remove_phone(udid: str, body: RemovePhone):
    """Forget a phone; optionally uninstall the XCUITest helper and unpair it."""
    from runner.remove_phone import remove
    if _busy_run(udid):
        raise HTTPException(409, "That phone is busy with a run. Stop it first.")
    steps = remove(udid, helper=body.helper, unpair=body.unpair)
    _device_cache["at"] = 0.0
    _slow_cache["signing"].pop(udid, None)
    return {"steps": steps}


@app.post("/api/runs/{name}/stop")
def api_stop(name: str):
    with _lock:
        waiting = next((q for q in _queue if q["run"] == name), None)
        if waiting:
            _queue.remove(waiting)
    if waiting:
        _give_up_queued(waiting, "stopped", None)
        return {"stopped": True}
    with _lock:
        run = _active.get(name)
    if run is None or run["proc"].poll() is not None:
        return {"stopped": False}
    run["stopping"] = True
    run["proc"].send_signal(signal.SIGTERM)

    def force():                      # the script ignored the stop (stuck in one long call)
        time.sleep(STOP_GRACE_SEC)
        if run["proc"].poll() is None:
            try:
                os.killpg(run["proc"].pid, signal.SIGKILL)
            except OSError:
                pass
    threading.Thread(target=force, daemon=True).start()
    return {"stopped": True}


# ---------------------------------------------------------------- inspector

def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def _inspector(udid: str) -> dict:
    with _lock:
        ins = _inspectors.get(udid)
    if not ins:
        raise HTTPException(404, "No inspector is open on that phone. Start one first.")
    if ins["proc"].poll() is not None:
        raise HTTPException(409, "The inspector has closed. Start it again.")
    return ins


def _forward(ins: dict, method: str, path: str, body: dict | None = None, timeout: int = 60):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request("http://127.0.0.1:%d%s" % (ins["port"], path), data=data, method=method,
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as reply:
            return json.load(reply)
    except urllib.error.HTTPError as error:
        try:
            detail = json.load(error).get("detail")
        except ValueError:
            detail = str(error)
        raise HTTPException(502, detail or "The inspector could not do that.")
    except OSError as error:
        raise HTTPException(503, "The inspector is not answering yet (%s)." % error)


@app.post("/api/inspect/{udid}/start")
def api_inspect_start(udid: str):
    with _lock:
        ins = _inspectors.get(udid)
    if ins and ins["proc"].poll() is None:
        return {"state": "running"}
    phone = next((d for d in device_list(fresh=True) if d["udid"] == udid), None)
    if phone is None:
        raise HTTPException(404, "That phone is not attached.")
    if phone["status"] == "busy":
        raise HTTPException(409, "%s is running a script. Wait for it, or stop it." % phone["name"])
    if phone["status"] != "ready":
        raise HTTPException(409, "%s is not ready: %s" % (phone["name"], phone["blocker"]))
    ensure_appium()
    port = _free_port()
    log_name = "inspect_%s" % datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    log = open(os.path.join(LOGS, log_name + ".log"), "a", buffering=1)
    proc = subprocess.Popen(
        [sys.executable, "-u", "-m", "runner.inspect", "--udid", udid, "--wda-port", str(phone["wda_port"]),
         "--port", str(port), "--server", appium_url()],
        cwd=ROOT, stdout=log, stderr=log, start_new_session=True)
    with _lock:
        _inspectors[udid] = {"proc": proc, "port": port, "log": log_name, "name": phone["name"],
                             "started_at": int(time.time() * 1000)}
    _device_cache["at"] = 0.0
    return {"state": "starting"}


@app.get("/api/inspect/{udid}")
def api_inspect_state(udid: str):
    """starting | ready | closed, with the startup log so the page can show progress."""
    with _lock:
        ins = _inspectors.get(udid)
    if not ins:
        return {"state": "none", "log": []}
    lines = _log_lines(ins["log"])
    alive = ins["proc"].poll() is None
    ready = alive and any("[inspect] ✓ ready" in line for line in lines)
    return {"state": "ready" if ready else "starting" if alive else "closed",
            "log": [l for l in lines if l.startswith(("[preflight]", "[inspect]"))][-30:],
            "name": ins["name"], "started_at": ins["started_at"]}


@app.get("/api/inspect/{udid}/snap")
def api_inspect_snap(udid: str):
    return _forward(_inspector(udid), "GET", "/snap", timeout=90)


class InspectAction(BaseModel):
    x: float | None = None
    y: float | None = None
    direction: str | None = None
    bundle: str | None = None
    text: str | None = None


@app.post("/api/inspect/{udid}/do/{action}")
def api_inspect_do(udid: str, action: str, body: InspectAction):
    if action not in ("tap", "scroll", "home", "launch", "type", "lock", "unlock", "record_start", "record_stop"):
        raise HTTPException(404, "Unknown action.")
    return _forward(_inspector(udid), "POST", "/" + action, body.model_dump(exclude_none=True))


@app.get("/api/inspect/{udid}/apps")
def api_inspect_apps(udid: str):
    """Installed apps plus Apple's own, for the Open app list."""
    from runner.apps import installed_apps
    return installed_apps(udid)


@app.post("/api/inspect/{udid}/stop")
def api_inspect_stop(udid: str):
    with _lock:
        ins = _inspectors.pop(udid, None)
    if ins and ins["proc"].poll() is None:
        ins["proc"].send_signal(signal.SIGTERM)
        def force():
            time.sleep(STOP_GRACE_SEC)
            if ins["proc"].poll() is None:
                try:
                    os.killpg(ins["proc"].pid, signal.SIGKILL)
                except OSError:
                    pass
        threading.Thread(target=force, daemon=True).start()
    _device_cache["at"] = 0.0
    return {"stopped": bool(ins)}


# ---------------------------------------------------------------- settings, storage, scripts

class SettingsBody(BaseModel):
    values: dict


@app.get("/api/settings")
def api_settings():
    return {"schema": user_settings.SCHEMA, "values": user_settings.load()}


@app.put("/api/settings")
def api_settings_save(body: SettingsBody):
    values, errors = user_settings.save(body.values)
    if errors:
        raise HTTPException(400, "; ".join("%s %s" % (next(i["label"] for i in user_settings.SCHEMA if i["key"] == k), why)
                                           for k, why in errors.items()))
    user_settings.apply_env(values)
    _slow_cache["at"] = 0.0                       # signing may have changed
    return {"schema": user_settings.SCHEMA, "values": values}


def _in_use() -> set[str]:
    with _lock:
        return {n for n, r in _active.items() if r["proc"].poll() is None} | {q["run"] for q in _queue}


@app.get("/api/storage")
def api_storage():
    from runner.storage import folder_size
    runs = glob.glob(os.path.join(RESULTS, "*", "result.json"))
    return {"runs": len(runs), "bytes": {"results": folder_size(RESULTS), "logs": folder_size(LOGS),
                                         "files": folder_size(FILES)}}


class Cleanup(BaseModel):
    days: int


@app.post("/api/storage/cleanup")
def api_storage_cleanup(body: Cleanup):
    """Delete runs older than N days: their result, log and files."""
    import shutil
    from runner.storage import old_runs
    if body.days < 1:
        raise HTTPException(400, "Keep at least one day.")
    names = old_runs(all_runs(), int(time.time() * 1000), body.days, _in_use())
    for name in names:
        shutil.rmtree(os.path.join(RESULTS, name), ignore_errors=True)
        shutil.rmtree(os.path.join(FILES, name), ignore_errors=True)
        try:
            os.remove(os.path.join(LOGS, name + ".log"))
        except OSError:
            pass
    return {"deleted": len(names), **api_storage()}


class DeleteScript(BaseModel):
    path: str


@app.post("/api/scripts/delete")
def api_script_delete(body: DeleteScript):
    """Move a script to trash/<time>/ (git-ignored) and drop it from its project.json."""
    import shutil
    project, script = find_script(body.path)
    if not script:
        raise HTTPException(404, "Unknown script.")
    full = os.path.realpath(os.path.join(ROOT, script["path"]))
    allowed = (os.path.join(ROOT, "scripts") + os.sep, os.path.join(ROOT, "projects") + os.sep)
    if not full.startswith(allowed):
        raise HTTPException(400, "Only scripts in scripts/ or projects/ can be deleted here.")
    with _lock:
        busy = any(r["script"] == script["name"] and r["proc"].poll() is None for r in _active.values()) \
            or any(q["script"] == script["name"] for q in _queue)
    if busy:
        raise HTTPException(409, "%s is running or queued. Wait for it, or stop it first." % script["name"])
    trash = os.path.join(ROOT, "trash", datetime.now().strftime("%Y-%m-%d_%H-%M-%S"), script["path"])
    os.makedirs(os.path.dirname(trash), exist_ok=True)
    shutil.move(full, trash)
    config_path = os.path.join(os.path.dirname(full), "project.json")
    try:
        with open(config_path) as handle:
            config = json.load(handle)
        if os.path.basename(full) in (config.get("scripts") or {}):
            config["scripts"].pop(os.path.basename(full))
            with open(config_path, "w") as handle:
                json.dump(config, handle, indent=2)
                handle.write("\n")
    except (OSError, ValueError):
        pass
    return {"deleted": script["path"], "trash": os.path.relpath(trash, ROOT)}


app.mount("/files", StaticFiles(directory=FILES, check_dir=False), name="files")
app.mount("/", StaticFiles(directory=WEB, html=True), name="web")
