"""Per-case test reporting for Far_Auto scripts.

Without this a script is one pass/fail: `result.json` says "error" and a CI job knows something
broke, not what. With it a run reports which case failed, at which step, why, and with a screenshot
of the screen at the moment it happened.

Scripts do not import this module — `automator` re-declares the four public names so they appear in
the API Reference, the editor autocomplete and the MCP proxy like everything else:

    with a.test_case("PAY-101", "Checkout with a saved card"):
        with a.step("Open cart"):
            a.require(a.click_id("com.shop:id/cart"), "cart tappable")   # hard: ends this case
        a.check_equal(a.get_text_by(resource_id="…/total"), "₹249", "total")  # soft: carries on

**Hard vs soft is the whole design.** `require` ends the case at the first thing that makes the rest
meaningless — there is no point asserting the total on a screen that never opened. `check`/`check_equal`
record and continue, so one run reports five real problems instead of the first one.

**This module raises, and that is a deliberate carve-out** from the automator rule that nothing raises
into user scripts. `TestFailed` escapes only as far as the enclosing `with test_case(...)`, which
catches it. Outside a case there is nothing to catch it, so `require` there records nothing and
returns the condition — a bare `require` in a script with no cases must not kill the script.

`ScriptStopped` is never caught. It subclasses `BaseException`, and `__exit__` re-raises anything that
is not a `TestFailed`, so stopping a run still stops it instantly from inside a case.
"""

import base64
import json
import time

import automator


class TestFailed(Exception):
    """Raised by require()/fail_case() to end the current case. Caught by the enclosing test_case."""
    pass


class CaseSkipped(Exception):
    """Raised by skip_case() to end the current case as skipped rather than failed.

    A separate type because a skip is not a soft failure: a device without the feature under test has
    not disproved anything, and reporting it as a failure would train people to ignore red.
    """
    pass


class _State:
    """Per-script reporting state, reset imperatively by Kotlin around every exec().

    Reset at the call site rather than on import: a module is imported once per process and Chaquopy
    keeps that process across runs, so import-time initialisation would leak one script's half-finished
    case into the next one's report. Resetting where the script starts makes that impossible.
    """

    def __init__(self):
        self.session = None      # the run this state belongs to; None outside a run
        self.script = ""
        self.case = None         # the case currently open, or None
        self.steps = []          # step names, innermost last
        self.step_open = []      # per open step: where it started (checks, time), innermost last
        self.seq = 0             # case counter, for artifact filenames
        self.step_shots = True   # screenshot at the end of every step (set_step_screenshots)
        self.shot_level = "every"  # set_screenshot_level: "every" step, or "normal" (the steps that matter)
        self.last_capture = None # (time, artifact record) of the most recent _capture
        self.marks = []          # automator.mark(): {bounds, label, depth}, drawn on every capture
        self.finished = []       # (case id, outcome) of each case this script finished - the summary line


_STATE = _State()


# ---------------------------------------------------------------------------------------------
# Lifecycle — called by ScriptExecutionService, not by scripts
# ---------------------------------------------------------------------------------------------

def _begin(session, script_name):
    _STATE.session = session
    _STATE.script = script_name or ""
    _STATE.case = None
    _STATE.steps = []
    _STATE.step_open = []
    _STATE.seq = 0
    _STATE.step_shots = True
    _STATE.shot_level = "every"
    _STATE.last_capture = None
    _STATE.marks = []
    _STATE.finished = []


def _end():
    # An unclosed case means the script ended inside one — a stop, or an exception that escaped the
    # with-block. Record it rather than dropping it: "we got as far as PAY-101" is worth reading.
    if _STATE.case is not None:
        _STATE.case["outcome"] = "error"
        _STATE.case["message"] = _STATE.case.get("message") or "case did not finish"
        _log_case_end(_STATE.case)
        _emit(_STATE.case)
    _log_summary()
    _STATE.finished = []
    _STATE.session = None
    _STATE.case = None
    _STATE.steps = []
    _STATE.marks = []


def _active():
    """True when reporting calls belong to the run that is actually executing.

    Guards against an MCP `call_automator`, which forces ``current_session = 0`` for the duration of
    the call: without this it could inject checks into a live run's report from outside it.
    """
    return _STATE.session is not None and _STATE.session == automator.current_session


def _in_case():
    """True when a raising check has an enclosing `with test_case(...)` that will catch it.

    Both halves matter. Without an open case there is nothing to catch a `TestFailed`, so a stray
    `require()` in an ordinary script would kill it. Without the session check an MCP
    ``call_automator("require", ...)`` — which forces ``current_session = 0`` — would raise into the
    proxy while a real run happened to have a case open, and record nothing either way.
    """
    return _active() and _STATE.case is not None


def _emit(case):
    """Hand one finished case to Kotlin. Never raises — reporting must not break the script."""
    report = getattr(automator, "report", None)
    if report is None:
        return
    try:
        report.recordCase(json.dumps(case))
    except Exception:
        pass


def _capture(label):
    """Screenshot the current screen into the run's artifact dir. Returns an artifact record or None.

    Wrapped end to end because a capture failure must never upgrade a *failed* case into an *errored*
    one — the assertion is the finding, the image is a convenience. On a FLAG_SECURE screen the capture
    comes back empty, and the record says `unavailable` and carries diagnose_screen()'s verdict instead
    of a black JPEG that looks like a bug in the test.
    """
    report = getattr(automator, "report", None)
    if report is None:
        return None
    try:
        data = automator.take_screenshot()
    except Exception:
        data = None

    # A black or blank capture - a FLAG_SECURE video player - or no
    # capture at all: draw the screen's layout from the UI tree instead (the tree is not affected by
    # FLAG_SECURE), so the report shows the screen rather than a black rectangle. A usable capture is
    # kept as taken, except that a black picture-in-picture window on it is drawn into, and anything
    # the test pointed at with automator.mark() is outlined - on either kind of image.
    blank = _blank_kind(data)
    marks = [{"bounds": m["bounds"], "label": m["label"]} for m in _STATE.marks]
    image, why = None, None
    if not data or blank:
        why = blank or "protected"
        layers = _screen_layers()
        # Nothing to draw (no tree, no marks): keep the capture as it is - an empty wireframe says
        # less than the black picture does.
        if layers or marks:
            image = _wireframe(data, layers, marks, why, keep_base=False)
    else:
        windows = _protected_windows(data)
        if windows or marks:
            why = "window" if windows else None
            image = _wireframe(data, windows, marks, why or "", keep_base=True)
    if image:
        try:
            _STATE.seq += 1
            name = "%03d_%s.jpg" % (_STATE.seq, _safe(label))
            stored = report.saveArtifact(_STATE.script, name, image)
            if stored:
                record = {"name": label, "kind": "image", "status": "saved", "file": stored}
                if why:
                    record["wireframe"] = why
                if marks:
                    record["marks"] = [m["label"] for m in marks]
                _STATE.last_capture = (time.time(), record)
                return record
        except Exception:
            pass

    if not data:
        record = {"name": label, "kind": "image", "status": "unavailable"}
        try:
            diag = automator.diagnose_screen(screenshot_probe=False) or {}
            record["reason"] = diag.get("verdict") or "no screenshot"
            record["hint"] = diag.get("hint")
        except Exception:
            record["reason"] = "no screenshot"
        _STATE.last_capture = (time.time(), record)
        return record

    try:
        _STATE.seq += 1
        name = "%03d_%s.jpg" % (_STATE.seq, _safe(label))
        stored = report.saveArtifact(_STATE.script, name, data)
        if not stored:
            return {"name": label, "kind": "image", "status": "unavailable", "reason": "write failed"}
        record = {"name": label, "kind": "image", "status": "saved", "file": stored}
        _STATE.last_capture = (time.time(), record)
        return record
    except Exception:
        return {"name": label, "kind": "image", "status": "unavailable", "reason": "write failed"}


def _blank_kind(data):
    """"black" / "blank" / "" for a capture, by the dashboard's rule (Wireframe.kt on the phone)."""
    if not data:
        return ""
    try:
        return str(automator.bridge.screenshotBlankKind(data) or "")
    except Exception:
        return ""       # no bridge (off-device) or an unreadable image: treat the capture as usable


def _screen_layers():
    """The active window's tree as one whole-screen layer, or [] when there is none."""
    try:
        root = (automator.dump_tree() or {}).get("root")
        return [{"tree": root}] if root else []
    except Exception:
        return []


def _protected_windows(data):
    """App windows that are NOT the active one, smaller than the screen, and black in the capture -
    a picture-in-picture player over the home screen - each as a layer {tree, bounds} to draw into.

    The whole-frame check cannot see these: the home screen around the window is ordinary, so the
    capture reads as usable while the player in it is a black box. Type 1 is TYPE_APPLICATION, so a
    dark status bar, navigation bar or keyboard is never mistaken for one.
    """
    try:
        sw, sh = automator.get_screen_size()
        out = []
        for w in json.loads(str(automator.bridge.getWindows() or "[]")):
            if w.get("type") != 1 or w.get("active") or not w.get("tree"):
                continue
            l, t, r, b = [int(v) for v in str(w.get("bounds")).split(",")]
            if (r - l) * (b - t) >= 0.9 * sw * sh:
                continue
            if automator.bridge.screenshotRegionBlankKind(data, l, t, r, b):
                out.append({"tree": w["tree"], "bounds": w["bounds"]})
        return out
    except Exception:
        return []


def _wireframe(data, layers, marks, why, keep_base):
    """Wireframe.draw on the phone: base64 JPEG of the layers and marks over the capture, or None."""
    try:
        w, h = automator.get_screen_size()
        return automator.bridge.wireframeJpeg(data or None, json.dumps(layers), json.dumps(marks),
                                              int(w), int(h), str(why), bool(keep_base))
    except Exception:
        return None


def _mark(target, label):
    """automator.mark(): remember an element's bounds to outline on this step's captures."""
    if not _in_case():
        return False
    try:
        bounds = target.get("bounds") if isinstance(target, dict) else target
        parts = [int(float(v)) for v in str(bounds).split(",")]
        if len(parts) != 4 or parts[2] <= parts[0] or parts[3] <= parts[1]:
            return False
        _STATE.marks.append({"bounds": ",".join(str(v) for v in parts), "label": str(label or ""),
                             "depth": len(_STATE.steps)})
        return True
    except Exception:
        return False


def _safe(text):
    keep = [c if (c.isalnum() or c in "-_") else "_" for c in str(text)[:40]]
    return ("".join(keep)).strip("_") or "capture"


# ---------------------------------------------------------------------------------------------
# Public surface (re-declared as thin wrappers in automator.py)
# ---------------------------------------------------------------------------------------------

# ---------------------------------------------------------------------------------------------
# The run log - one line per case start / end, per step, per FAILED check, and a summary
# ---------------------------------------------------------------------------------------------
#
# The live log (dashboard terminal, the chip's strip, /logs, the saved log file) is what somebody
# watches first, and it used to show nothing between "Starting script" and "Script finished" unless
# the test printed its own lines - two minutes of silence for the watermark test (2026-10-05). Logged
# here, so every test reads the same with no print() of its own. Passing checks are NOT logged (they
# are in the report, and would bury the failures); failed ones are, as they happen. Fixed prefixes
# ([case], [step], [check], [summary]) so a log can be grepped. Never raises.

_MARK = {"passed": "✓ PASS", "failed": "✗ FAIL", "skipped": "○ SKIP", "error": "! ERROR"}


def _log(line):
    try:
        print(line)
    except Exception:
        pass


def _log_case_end(case):
    try:
        secs = (case.get("finished_at") or int(time.time() * 1000)) - case.get("started_at", 0)
        oc = case.get("outcome") or "?"
        msg = case.get("message") if oc != "passed" else None
        _log("[case] %s  %s  (%.1fs)%s" % (_MARK.get(oc, oc), case.get("id"), secs / 1000.0,
                                         (" - " + str(msg)[:200]) if msg else ""))
        _STATE.finished.append((case.get("id"), oc))
    except Exception:
        pass


def _log_summary():
    if not _STATE.finished:
        return
    counts = {}
    for _, oc in _STATE.finished:
        counts[oc] = counts.get(oc, 0) + 1
    order = ("passed", "failed", "error", "skipped")
    parts = ["%d %s" % (counts[o], o) for o in order if counts.get(o)]
    bad = [cid for cid, oc in _STATE.finished if oc in ("failed", "error")]
    _log("[summary] %s: %s%s" % (_STATE.script or "script", ", ".join(parts),
                                 (" - not passed: " + ", ".join(bad)) if bad else ""))


class _CaseContext:
    def __init__(self, case_id, name):
        self.case_id = case_id
        self.name = name

    def __enter__(self):
        if not _active():
            return self
        if _STATE.case is not None:
            # Nesting would make "which case failed" ambiguous. Close the outer one honestly rather
            # than silently reparenting its checks.
            _STATE.case["outcome"] = "error"
            _STATE.case["message"] = "a new case started before this one finished"
            _emit(_STATE.case)
        _STATE.case = {
            "id": str(self.case_id),
            "name": str(self.name or ""),
            "started_at": int(time.time() * 1000),
            "outcome": "passed",
            "checks": [],
            "artifacts": [],
            "steps": [],
        }
        _STATE.steps = []
        _STATE.step_open = []
        _log("[case] ▶ %s  %s" % (self.case_id, self.name or ""))
        return self

    def __exit__(self, exc_type, exc, tb):
        if not _active() or _STATE.case is None:
            return False
        case = _STATE.case
        case["finished_at"] = int(time.time() * 1000)

        if exc_type is not None:
            if issubclass(exc_type, CaseSkipped):
                case["outcome"] = "skipped"
                case.setdefault("message", str(exc))
                _finish(case)
                return True
            if issubclass(exc_type, TestFailed):
                # A deliberate stop-this-case. Already recorded by require/fail_case; swallow it so
                # the script continues with the next case.
                case["outcome"] = "failed"
                case.setdefault("message", str(exc))
                _finish(case)
                return True
            # Anything else — including ScriptStopped, which is a BaseException — belongs to the
            # script, not to us. Record what we know and let it propagate.
            case["outcome"] = "error"
            case["message"] = "%s: %s" % (exc_type.__name__, exc)
            # Capture for ordinary exceptions only. ScriptStopped is a BaseException and not an
            # Exception, and screenshotting a run the user just stopped wastes seconds on the way out.
            if issubclass(exc_type, Exception):
                art = _capture("error_%s" % case["id"])
                if art:
                    case["artifacts"].append(art)
            _finish(case)
            return False

        if any(c.get("ok") is False for c in case["checks"]):
            case["outcome"] = "failed"
        _shoot_case_end(case)
        _finish(case)
        return False


def _finish(case):
    _log_case_end(case)
    _STATE.case = None
    _STATE.steps = []
    _STATE.step_open = []
    _STATE.marks = []
    _emit(case)


class _StepContext:
    """A labelled phase of a case - and, since 2026-09-30, a RECORD in the report: its outcome, how
    long it took, and a screenshot of the screen as it ended (case["steps"]).

    Outcome: `failed` if the step ended the case (require) or any check inside it failed; `skipped`
    if the case was skipped inside it; `error` on an unexpected exception; `stopped` when the run was
    stopped; else `passed`. The screenshot is taken as the step ends - after its last action, which
    is the screen the step produced - except that a step which already captured its own failure
    reuses that image instead of taking a second one. None for a stopped run (seconds wasted on the
    way out), and a FLAG_SECURE screen records `unavailable` with the reason instead of a black JPEG.
    """

    def __init__(self, name, screenshot=None):
        self.name = str(name)
        self.screenshot = screenshot     # True = always, False = never, None = the level decides

    def __enter__(self):
        if _active():
            _STATE.steps.append(self.name)
            case = _STATE.case
            _STATE.step_open.append({
                "started": time.time(),
                "checks_at": len(case["checks"]) if case else 0,
                "path": " / ".join(_STATE.steps),
                "screenshot": self.screenshot,
            })
            _log("[step] %s▸ %s" % ("  " * len(_STATE.steps), self.name))
        return self

    def __exit__(self, exc_type, exc, tb):
        if not _active() or not _STATE.steps:
            return False
        opened = _STATE.step_open.pop() if _STATE.step_open else None
        depth = len(_STATE.steps)
        _STATE.steps.pop()
        case = _STATE.case
        if case is None or opened is None:
            return False
        # Marked in THIS step (or deeper): the mark exists to be seen, so the step is worth a picture.
        opened["marked"] = any(m["depth"] >= depth for m in _STATE.marks)
        try:
            _record_step(case, opened, exc_type)
        except Exception:
            pass    # reporting must never break the script
        # A mark belongs to the step it was made in: drawn on that step's screenshot, then gone.
        _STATE.marks = [m for m in _STATE.marks if m["depth"] < depth]
        return False


def _record_step(case, opened, exc_type):
    if exc_type is None:
        failed = any(c.get("ok") is False for c in case["checks"][opened["checks_at"]:])
        outcome = "failed" if failed else "passed"
    elif issubclass(exc_type, CaseSkipped):
        outcome = "skipped"
    elif issubclass(exc_type, TestFailed):
        outcome = "failed"
    elif issubclass(exc_type, Exception):
        outcome = "error"
    else:
        outcome = "stopped"     # ScriptStopped: a BaseException, deliberately not an Exception

    step = {
        "name": opened["path"],
        "started_at": int(opened["started"] * 1000),
        "finished_at": int(time.time() * 1000),
        "outcome": outcome,
    }
    if _STATE.step_shots and outcome != "stopped" and _step_wants_shot(opened, outcome):
        shot = None
        last = _STATE.last_capture
        if outcome in ("failed", "error") and last and last[0] >= opened["started"]:
            shot = last[1]      # the failure's own screenshot: the same screen, taken already
        else:
            shot = _capture("step_%s_%d" % (case["id"], len(case["steps"]) + 1))
            if shot:
                shot["step"] = opened["path"]
                case["artifacts"].append(shot)
        if shot:
            step["screenshot"] = {k: shot[k] for k in ("file", "status", "reason", "wireframe", "marks")
                                  if k in shot}
    case["steps"].append(step)


def _step_wants_shot(opened, outcome):
    """Whether a step's end gets a screenshot. "every": yes. "normal": only the steps that matter - a
    failed one, one with a mark, one opened with screenshot=True. The screen a case ENDS on is taken
    by _shoot_case_end instead, since a step cannot know it is the last. screenshot=False: never."""
    want = opened.get("screenshot")
    if want is not None:
        return bool(want) or outcome in ("failed", "error")
    if _STATE.shot_level == "every":
        return True
    return outcome in ("failed", "error") or bool(opened.get("marked"))


def _shoot_case_end(case):
    """"normal" level: the screen a case ended on, attached to its last step when that step passed
    and has no picture of its own. (A case that ended ON a failure already has that capture; one
    with an earlier soft failure carried on, and where it ended is still worth a picture.)"""
    if _STATE.shot_level != "normal" or not _STATE.step_shots or not case["steps"]:
        return
    last = case["steps"][-1]
    if last.get("screenshot") or last.get("outcome") not in ("passed",):
        return
    try:
        shot = _capture("step_%s_%d" % (case["id"], len(case["steps"])))
        if shot:
            shot["step"] = last["name"]
            case["artifacts"].append(shot)
            last["screenshot"] = {k: shot[k] for k in ("file", "status", "reason", "wireframe", "marks")
                                  if k in shot}
    except Exception:
        pass    # reporting must never break the script


def _set_step_shots(enabled):
    _STATE.step_shots = bool(enabled)
    return True


SHOT_LEVELS = ("normal", "every")


def _set_shot_level(level):
    level = str(level or "").strip().lower()
    if level not in SHOT_LEVELS:
        return False
    _STATE.shot_level = level
    return True


def _record(ok, message, detail=None, capture_on_fail=True):
    """Adds one check to the open case and returns `ok` unchanged, so callers can branch on it."""
    if not _active() or _STATE.case is None:
        return ok
    check = {
        "ok": bool(ok),
        "message": str(message),
        "at": int(time.time() * 1000),
    }
    if _STATE.steps:
        check["step"] = " / ".join(_STATE.steps)
    if detail:
        check["detail"] = str(detail)
    _STATE.case["checks"].append(check)
    if not ok:
        _log("[check] %s✗ %s" % ("  " * (len(_STATE.steps) + 1), str(message)[:300]))

    if not ok and capture_on_fail:
        art = _capture("%s_%d" % (_STATE.case["id"], len(_STATE.case["checks"])))
        if art:
            _STATE.case["artifacts"].append(art)
    return bool(ok)
# ---------------------------------------------------------------------------------------------
# Evidence on purpose (attach / attach_screenshot)
# ---------------------------------------------------------------------------------------------
#
# _capture above fires on the FAILURE path only, which leaves a green-but-wrong run with nothing on
# disk to examine — and there is no logcat over this path, so there is no second place to look. These
# two let a test record what it saw while it was passing.
#
# **Both require an open case**, and return False outside one. The file would still write, but nothing
# in result.json would reference it: /result/artifact is fetched BY NAME, so an artifact no case
# mentions is an artifact nobody can find. Refusing is honest; writing an invisible file is not.

_ATTACH_MAX_BYTES = 256 * 1024


def _attach_text(name, text):
    """Write named text into the run's artifact dir and reference it from the open case.

    Wrapped end to end, like _capture: recording evidence must never turn a passing case into an
    errored one. The assertion is the finding; the attachment is a convenience.
    """
    if not _in_case():
        return False
    report = getattr(automator, "report", None)
    if report is None:
        return False
    try:
        if isinstance(text, str):
            body = text
        else:
            # A dict/list is what get_all_text(), diagnose_screen() and find_elements() hand back, so
            # accepting one directly is the common case rather than a convenience.
            try:
                body = json.dumps(text, indent=2, default=str)
            except Exception:
                body = str(text)

        data = body.encode("utf-8")
        truncated = False
        if len(data) > _ATTACH_MAX_BYTES:
            # Cut on a character boundary, never mid-sequence, then say so in the file itself — a
            # silently shortened dump is worse than no dump, because it reads as complete.
            body = data[:_ATTACH_MAX_BYTES].decode("utf-8", "ignore")
            body += "\n\n[truncated at %d bytes]\n" % _ATTACH_MAX_BYTES
            data = body.encode("utf-8")
            truncated = True

        _STATE.seq += 1
        fname = "%03d_%s.txt" % (_STATE.seq, _safe(name))
        # saveArtifact takes base64 because it is shared with the screenshot path, which is base64
        # all the way from AccessibilityService.takeScreenshot().
        stored = report.saveArtifact(_STATE.script, fname, base64.b64encode(data).decode("ascii"))
        if not stored:
            _STATE.case["artifacts"].append(
                {"name": str(name), "kind": "text", "status": "unavailable", "reason": "write failed"}
            )
            return False

        record = {"name": str(name), "kind": "text", "status": "saved", "file": stored}
        if truncated:
            record["truncated"] = True
        _STATE.case["artifacts"].append(record)
        return True
    except Exception:
        return False


def _attach_screenshot(label):
    """Capture the screen now and hang it off the open case — the same path a failure uses.

    Returns False on a FLAG_SECURE screen, where _capture records `unavailable` plus
    diagnose_screen()'s verdict. That record is still attached: "the screen could not be read, and
    here is why" is evidence, and a black JPEG that reads as a broken test is not.
    """
    if not _in_case():
        return False
    try:
        art = _capture(label or "screenshot")
        if not art:
            return False
        _STATE.case["artifacts"].append(art)
        return art.get("status") == "saved"
    except Exception:
        return False
