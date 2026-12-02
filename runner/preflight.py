"""Before every run, for any app: phone connected, UI Automation permitted, Auto-Lock Never."""

from __future__ import annotations

import re
import threading
import time

from runner import devices

WAIT_SEC = 120
POLL_SEC = 2
REMIND_SEC = 15
HINT_AFTER_SEC = 5   # a session that is quicker than this needed no passcode


class PreflightFailed(Exception):
    """The phone is not ready and the run cannot start."""


# ---------------- pure ----------------

def parse_lock_state(text: str) -> bool | None:
    """True when devicectl reports the phone locked (a passcode is needed to use it now), False when unlocked, None when the output has no answer."""
    m = re.search(r"passcodeRequired\s*:\s*(true|false)", text or "")
    return None if not m else m.group(1) == "true"


def permission_message(locked: bool | None) -> str:
    if locked:
        return "Unlock the iPhone, then enter your passcode on the 'Enable UI Automation' screen..."
    return "Enter your iPhone passcode on the 'Enable UI Automation' screen to continue..."


# ---------------- host ----------------

def is_locked(udid: str) -> bool | None:
    out = devices._run(["xcrun", "devicectl", "device", "info", "lockState", "--device", udid],
                       timeout=15)
    return parse_lock_state(out)


def describe(device: dict) -> str:
    return "%s (%s), iOS %s" % (device.get("name") or "iPhone", device.get("model") or "?",
                                device.get("ios") or "?")


def wait_for_phone(udid: str | None, say=print, timeout=WAIT_SEC, poll=POLL_SEC,
                   survey=devices.survey, clock=time.monotonic, sleep=time.sleep) -> dict:
    """Step 1."""
    start, told = clock(), False
    while True:
        attached = survey()
        match = [d for d in attached if not udid or d["udid"] == udid]
        if match:
            say("[preflight] ✓ phone connected: %s" % describe(match[0]))
            return match[0]
        if not told:
            say("[preflight] Connect the iPhone with a cable and tap Trust on it...")
            told = True
        if clock() - start >= timeout:
            raise PreflightFailed("No phone connected within %d seconds. Plug it in, unlock it "
                                  "and tap Trust, then run again." % timeout)
        sleep(poll)


def check_signing(udid: str, say=print, check=None) -> dict:
    """Step 1b."""
    from runner import signing
    result = (check or signing.check)(udid)
    mark = {"ok": "✓", "warn": "⚠"}.get(result["status"], "•")
    if not result["ok"]:
        raise PreflightFailed("%s. %s" % (result["message"], signing.RESIGN_FIX % udid))
    say("[preflight] %s %s" % (mark, result["message"]))
    return result


def refused_because_locked(error) -> bool:
    """XCUITest refuses at once, instead of waiting, when the phone is locked."""
    text = str(error)
    return "BSErrorCodeDescription=Locked" in text or "could not be, unlocked" in text


def wait_for_unlock(udid: str, say=print, timeout=WAIT_SEC, poll=POLL_SEC,
                    locked=is_locked, clock=time.monotonic, sleep=time.sleep) -> None:
    """Returns once the phone is unlocked (or its state cannot be read)."""
    start, told = clock(), False
    state = locked(udid)
    if state is False:
        say("[preflight] ✓ iPhone is unlocked")
    elif state is None:
        say("[preflight] lock state could not be read; carrying on")
    while state is True:
        if not told:
            say("[preflight] 🔒 iPhone is locked. Unlock it to continue...")
            told = True
        if clock() - start >= timeout:
            raise PreflightFailed("The iPhone stayed locked for %d minutes. Unlock it, then run again."
                                  % max(1, round(WAIT_SEC / 60)))
        sleep(poll)
        state = locked(udid)
    if told:
        say("[preflight] ✓ iPhone unlocked")


RETRY_SEC = 10


def connect_with_permission(connect, udid: str, say=print, timeout=WAIT_SEC, poll=POLL_SEC,
                            locked=is_locked, clock=time.monotonic, sleep=time.sleep,
                            diagnose=None, retry=RETRY_SEC):
    """Step 2."""
    from runner.signing import PHONE_FIXES, fix_lines

    deadline, fixing = clock() + timeout, None
    while True:
        wait_for_unlock(udid, say, max(1, deadline - clock()), poll, locked, clock, sleep)
        try:
            value = _connect_watching(connect, udid, say, deadline - clock(), poll, locked, clock,
                                      hint=fixing is None)
            if fixing:
                say("[preflight] ✓ %s" % PHONE_FIXES[fixing][2])
            return value
        except PreflightFailed:
            raise
        except Exception as error:
            kind = "locked" if refused_because_locked(error) else (diagnose(error) if diagnose else None)
            if kind not in PHONE_FIXES:
                raise
            if kind != fixing:
                if kind != "locked":
                    deadline = clock() + timeout      # the tester gets the full wait from now
                for line in fix_lines(kind):
                    say("[preflight] %s %s" % ("✗" if line == fix_lines(kind)[0] else " ", line))
                say("[preflight]   Waiting up to %d minutes; the run continues once it is fixed..."
                    % max(1, round(timeout / 60)))
                fixing = kind
            if clock() >= deadline:
                raise PreflightFailed(" ".join(fix_lines(kind)) + " Then run again.")
            say("[preflight] not yet; trying XCUITest again in %d seconds..." % retry)
            sleep(retry)


def _connect_watching(connect, udid, say, timeout, poll, locked, clock, hint=True):
    box = {}

    def worker():
        try:
            box["value"] = connect()
        except BaseException as exc:   # handed to the main thread
            box["error"] = exc

    thread = threading.Thread(target=worker, daemon=True)
    thread.start()
    start = clock()
    say("[preflight] Starting XCUITest...")
    last_state, last_said, hinted = object(), None, False
    while thread.is_alive():
        state = locked(udid)
        now = clock()
        due = last_said is None or now - last_said >= REMIND_SEC
        if state is True and (state != last_state or due):
            say("[preflight] 🔒 iPhone is locked. " + permission_message(True))
            last_said, hinted = now, True
        elif hint and state is not True and now - start >= HINT_AFTER_SEC and (last_state is True or due):
            say("[preflight] Waiting for XCUITest. " + permission_message(False))
            last_said, hinted = now, True
        last_state = state
        if now - start >= timeout:
            raise PreflightFailed("XCUITest did not connect within %d seconds. Unlock the iPhone, "
                                  "enter the passcode on the 'Enable UI Automation' screen, "
                                  "then run again." % timeout)
        thread.join(poll)
    if "error" in box:
        raise box["error"]
    if hinted:
        say("[preflight] ✓ permission granted, XCUITest connected")
    elif hint:
        say("[preflight] ✓ XCUITest connected (UI Automation already allowed)")
    else:
        say("[preflight] ✓ XCUITest connected")
    return box["value"]


# ---------------- step 3, needs a live session ----------------

def find_autolock(a, max_swipes=4):
    """On Settings > Display & Brightness: swipe down only until the Auto-Lock row itself is on screen."""
    from runner.sanity import autolock_value
    tree = None
    for i in range(max_swipes + 1):
        tree = (a.dump_tree() or {}).get("root")
        value = autolock_value(tree)
        if value is not None or i == max_swipes or not a.scroll("down"):
            return tree, value
        time.sleep(0.5)
    return tree, None


def open_display_settings(a, close_settings=None):
    """Settings > Display & Brightness, starting from Settings' main list."""
    if close_settings:
        close_settings()           # otherwise Settings reopens on whatever page it was left on
    a.require(a.launch_app("com.apple.Preferences"), "Settings launched")
    a.require(a.scroll_until(text="Display & Brightness", direction="down", max_swipes=6,
                             exact=True) is not None, "found the Display & Brightness row")
    a.require(a.click_text("Display & Brightness", exact=True, timeout_ms=5000),
              "opened Display & Brightness")

def ensure_autolock_never(a, app_bundle: str, say=print, close_settings=None) -> None:
    """Step 3, run inside a test case."""
    from runner.guard import visible_nodes
    from runner.sanity import autolock_ok, autolock_row

    with a.step("Open Settings > Display & Brightness"):
        open_display_settings(a, close_settings)

    with a.step("Read Auto-Lock"):
        tree, before = find_autolock(a)
        a.require(before is not None, "the Auto-Lock row was read")

    if autolock_ok(before):
        say("[preflight] ✓ Auto-Lock is Never")
    else:
        say("[preflight] Auto-Lock is %s, setting it to Never..." % before)
        with a.step("Set Auto-Lock to Never"):
            row = autolock_row(tree)
            a.require(row is not None and a.click_element(row), "opened the Auto-Lock row")
            a.require(a.wait_for_element(text="Never", timeout_ms=5000) is not None, "the Never option is shown")
            a.require(a.click_text("Never", exact=True, timeout_ms=3000), "tapped Never")
            time.sleep(0.5)
            back = [n for n in visible_nodes((a.dump_tree() or {}).get("root"), kind="Button")
                    if [int(v) for v in n["bounds"].split(",")][1] < 110
                    and [int(v) for v in n["bounds"].split(",")][0] < 60]
            a.require(bool(back) and a.click_element(back[0]), "tapped the back button")
            a.wait_for_element(text="Display & Brightness", timeout_ms=5000)
        with a.step("Read Auto-Lock again"):
            tree, after = find_autolock(a)
            a.require(autolock_ok(after), "Auto-Lock now reads Never (it reads %s)" % after)
            say("[preflight] ✓ Auto-Lock set to Never (was %s)" % before)

    with a.step("Close Settings, back to the app under test"):
        if close_settings:
            close_settings()
        a.require(a.launch_app(app_bundle), "the app under test is in front again")
