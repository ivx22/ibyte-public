import json
import time
import base64
import os

# testkit imports this module back. Safe because each only touches the other at CALL time, never
# at import time, so whichever loads first sees a partially-built module it never reads.
import testkit

bridge = None # Injected by ScriptExecutionService
report = None # Injected by ScriptExecutionService: the run's RunReport, or None outside a run
scripts_dir = "." # Injected by ScriptExecutionService
files_dir = "." # Injected by ScriptExecutionService (screenshots, etc.)
run_name = "run" # Injected by ScriptExecutionService: "<script>_<yyyy-MM-dd_HH-mm-ss>", the run log's own basename
current_session = 0

_import_dirs = []    # the folders _prepare_run put on sys.path, so the next run can take them off


def _prepare_run(script_path, root):
    """Internal, called by ScriptExecutionService right before each script runs: let it `import`
    other scripts. Search order: the script's own folder (e.g. scripts/MyApp/, where a shared
    myapp_common.py lives beside the tests), then scripts/ itself, for helpers shared across
    folders.

    Three things this must get right, because Chaquopy keeps ONE Python process across every run:
      - Modules imported from the scripts folder are dropped from sys.modules first, so an edit to a
        shared helper takes effect on the very next run instead of after an app restart - and no
        module-level state survives from one run into another, the same guarantee the fresh
        globals give the script itself.
      - The folders are APPENDED to sys.path, never inserted in front: a user script that happens to
        be called json.py or time.py must not shadow the standard library for everything else.
      - No bytecode is written. Python would otherwise create __pycache__/ inside scripts/, and the
        app lists every subfolder of scripts/ as a script folder."""
    import sys
    sys.dont_write_bytecode = True
    root_real = os.path.realpath(root) + os.sep
    for name, mod in list(sys.modules.items()):
        f = getattr(mod, "__file__", None)
        if f and os.path.realpath(f).startswith(root_real):
            del sys.modules[name]
    for d in _import_dirs:
        while d in sys.path:
            sys.path.remove(d)
    del _import_dirs[:]
    for d in (os.path.dirname(os.path.abspath(script_path)), os.path.abspath(root)):
        if d not in _import_dirs:
            _import_dirs.append(d)
            sys.path.append(d)
last_stopped_session = -1

# App-lifecycle transitions (launch / force-stop / close-from-recents) kick off full-screen
# animations and, for cold starts, real load time. A follow-up call fired immediately lands
# mid-transition and is silently dropped (e.g. force_stop_app() then launch_app() back-to-back
# did nothing). So these ops auto-settle by this many seconds before returning. Tune or disable
# (0) with set_app_settle().
_APP_SETTLE_SEC = 1.2


class ScriptStopped(KeyboardInterrupt):
    """[Control & Lifecycle] Exception raised on stop — a KeyboardInterrupt subclass, so a broad ``except Exception`` cannot swallow it.

    Subclasses KeyboardInterrupt — and therefore BaseException, NOT Exception — on
    purpose: a script's broad ``except Exception`` CANNOT swallow the stop signal, so
    stop is always honoured even in resilient try/except loops. Scripts that need
    cleanup on stop should use a ``finally:`` block, or catch
    ``(KeyboardInterrupt, automator.ScriptStopped)`` and then re-raise.
    """
    pass


def check_stop():
    """[Control & Lifecycle] Raise ScriptStopped if the user stopped the run. Call periodically in pure-Python loops."""
    # If the current session has been stopped, raise an un-swallowable stop signal.
    if current_session <= last_stopped_session:
        raise ScriptStopped("Script stopped by user")

def get_root():
    """[Screen Inspection] Full accessibility tree of the active window as a dict (or None if unavailable)."""
    check_stop()
    res = bridge.getRoot()
    return json.loads(res) if res else None

def click(x, y):
    """[Gestures & Input] Tap at screen coordinates (pixels). Returns True on success."""
    check_stop()
    return bridge.click(float(x), float(y))

def swipe(x1, y1, x2, y2, duration_ms=300):
    """[Gestures & Input] Swipe/drag from one point to another over the given duration."""
    check_stop()
    return bridge.swipe(float(x1), float(y1), float(x2), float(y2), int(duration_ms))

def press_back():
    """[Navigation & Apps] Back button (global action)."""
    check_stop()
    return bridge.pressBack()

def press_home():
    """[Navigation & Apps] Home button (global action)."""
    check_stop()
    return bridge.pressHome()

def press_recent():
    """[Navigation & Apps] Recents/overview button (global action)."""
    check_stop()
    return bridge.pressRecent()

def open_quick_settings():
    """[Navigation & Apps] Pull down the Quick Settings panel (global action) over the current app, which stays in front - it is not left the way Home leaves it. press_back() closes the panel."""
    check_stop()
    return bridge.openQuickSettings()

def launch_app(package_name):
    """[Navigation & Apps] Launch an app by package name. Returns True if a launch intent was found. Auto-settles (~1.2s, see set_app_settle) so a following call doesn't fire mid-launch-animation."""
    check_stop()
    result = bridge.launchApp(package_name)
    if result and _APP_SETTLE_SEC > 0:
        sleep(_APP_SETTLE_SEC)  # let the launch / app-switch animation settle before the next call
    return result

def input_text(text):
    """[Gestures & Input] Replace the text in the currently focused input field."""
    check_stop()
    return bridge.inputText(text, True)

def is_secure_window():
    """[Screen Inspection] True if the foreground window has no readable UI tree (banking/DRM apps). Use diagnose_screen() to find out WHY and what still works."""
    check_stop()
    return bridge.isSecureWindow()

def diagnose_screen(screenshot_probe=True):
    """[Screen Inspection] Explain why a screen is unreadable: returns a dict with a verdict (ok / flag_secure / tree_blocked / no_windows), a hint, per-window metadata and node counts. Use when dump_tree or take_screenshot come back empty."""
    check_stop()
    raw = bridge.diagnoseScreen(bool(screenshot_probe))
    return json.loads(raw) if raw else {}

def get_last_toast():
    """[Toasts] Text of the most recently captured toast (or None)."""
    check_stop()
    return bridge.getLastToast()

def clear_last_toast():
    """[Toasts] Forget the last captured toast."""
    check_stop()
    bridge.clearLastToast()

def get_last_toast_package():
    """[Toasts] Package name that posted the last captured toast."""
    check_stop()
    return bridge.getLastToastPackage()

def set_toast_filter(package_name=None):
    """[Toasts] Only capture toasts from this package; None captures from all apps."""
    # Only capture toasts from the given package; pass None to capture from all apps
    check_stop()
    bridge.setToastPackageFilter(package_name)

def wait_for_toast(timeout_ms=5000, package=None):
    """[Toasts] Poll until a toast appears; returns its text or None on timeout."""
    check_stop()
    start = time.time()
    while (time.time() - start) * 1000 < timeout_ms:
        check_stop()
        toast = get_last_toast()
        if toast:
            if package and get_last_toast_package() != package:
                time.sleep(0.2)
                continue
            return toast
        time.sleep(0.2)
    return None


def is_sms_capture_ready():
    """[SMS & OTP] True when SMS capture is switched on (Settings -> SMS & OTP) AND the SMS permission is granted. Check this before waiting on an OTP, or the wait just times out with nothing to show for it."""
    check_stop()
    try:
        return bool(bridge.smsCaptureEnabled()) and bool(bridge.hasSmsPermission())
    except Exception:
        return False


def get_recent_sms(since=None, sender=None, contains=None):
    """[SMS & OTP] Messages received at or after `since` (epoch seconds, default: the last 5 minutes), newest first, as [{"sender","text","time"}, ...]. `sender` and `contains` are case-insensitive SUBSTRING filters - use `sender="HDFCBK"`, not the full "VM-HDFCBK", because the two-letter route prefix rotates between operators while the entity stem does not. Returns [] if capture is off or nothing matched."""
    check_stop()
    if since is None:
        since = time.time() - 300
    try:
        raw = bridge.recentSms(float(since), sender, contains)
    except Exception:
        return []
    if not raw:
        return []
    try:
        return json.loads(raw)
    except Exception:
        return []


def extract_otp(text, length=0):
    """[SMS & OTP] Pull the one-time code out of a message body, or None if there isn't one. `length` pins the digit count (e.g. 6) and is the best way to disambiguate a message that also carries an amount or a reference number. Exposed separately so it can be used on text read from anywhere - a notification, a screen, an email."""
    check_stop()
    if not text:
        return None
    try:
        code = bridge.extractOtp(str(text), int(length))
    except Exception:
        return None
    return code or None


def wait_for_sms(timeout_ms=60000, since=None, sender=None, contains=None, grace_sec=90):
    """[SMS & OTP] Wait for a matching SMS and return it as {"sender","text","time","sent_time"}, or None on timeout. Same substring filters and the same `grace_sec` window as wait_for_otp(). `time` is when THIS device received it; `sent_time` is the carrier's own stamp and is on a different clock - never compare it to time.time(). Use this when the message format defeats the code extractor and you want to parse the body yourself."""
    check_stop()
    if since is None:
        since = time.time() - max(0, grace_sec)
    start = time.time()
    while (time.time() - start) * 1000 < timeout_ms:
        check_stop()
        hits = get_recent_sms(since=since, sender=sender, contains=contains)
        if hits:
            return hits[0]
        sleep(0.5)
    return None


def start_sms_consent():
    """[SMS & OTP] Call BEFORE the action that sends the OTP: starts Google's SMS User Consent listener for the next 5 minutes, so wait_for_otp() can still get the code when Android withholds the SMS itself. True when listening. Android 16+ delays an OTP carrying an SMS Retriever hash (11 characters at the end of the message) for 3 hours for every app except the default SMS app; this is the route it leaves open. Far_Auto taps the consent sheet's Allow itself. Needs SMS capture switched on (the same opt-in). The message it delivers has no sender - filter with contains=, not sender=."""
    check_stop()
    try:
        return bool(bridge.startSmsConsent())
    except Exception:
        return False


def stop_sms_consent():
    """[SMS & OTP] Stop the consent listener started by start_sms_consent(), so no consent sheet opens later over whatever the script does next. wait_for_otp() calls it itself once it has a code."""
    check_stop()
    try:
        bridge.stopSmsConsent()
    except Exception:
        pass


def get_sms_consent_state():
    """[SMS & OTP] The consent listener's state: "idle", "listening", "sheet" (the consent sheet is up), "received", "timeout", "denied" or "failed: <reason>"."""
    check_stop()
    try:
        return str(bridge.smsConsentState())
    except Exception:
        return "idle"


def _finish_consent():
    """A code is in hand: stop the consent listener, and if its sheet is already up, wait for it
    to close - otherwise it takes the active window from the field the caller is about to type
    into. On a phone where the SMS broadcast still works (Android 12-15) both routes fire, so
    this is the normal case there, not an edge case."""
    try:
        bridge.stopSmsConsent()
        deadline = time.time() + 10
        while time.time() < deadline and str(bridge.smsConsentState()) == "sheet":
            time.sleep(0.3)
    except Exception:
        pass


def wait_for_otp(timeout_ms=60000, since=None, sender=None, contains=None, length=0,
                 grace_sec=90, quiet=False):
    """[SMS & OTP] Wait for an incoming SMS containing a one-time code and return the code as a string, or None on timeout.

    Call it AFTER tapping the button that sends the OTP.

    `since` defaults to `grace_sec` before the call. The grace window exists because a script
    normally taps "Send OTP", waits for the next screen, and only then calls this - by which
    time the message may already have landed. Whenever the returned code came from before the
    call, that is stated in the log, so a stale code can never be used silently. `grace_sec=0`
    restores the strict "must arrive after this call" rule.

    Timestamps are the phone's own receipt time, NOT the carrier's SMSC stamp - those are
    different clocks and can differ by minutes.

    Filter with `contains="HDFC"` (matched against the body, which does not change) rather than
    the sender header, whose two-letter route prefix rotates between operators. `length=6` pins
    the digit count. On timeout it reports whether a matching code existed just outside the
    window, because a silent None is indistinguishable from a broken setup.
    """
    check_stop()
    # Fail fast rather than waiting out the full timeout. With capture off there is nothing to wait
    # FOR, and a minute of silence followed by None is what made this look like a broken device
    # instead of an unflipped switch.
    if not is_sms_capture_ready():
        if not quiet:
            print("[otp] SMS capture is not ready on this device — turn it on in "
                  "Settings -> SMS & OTP and grant the SMS permission. Not waiting.")
        return None
    called_at = time.time()
    if since is None:
        since = called_at - max(0, grace_sec)
    start = time.time()
    beat = start
    while (time.time() - start) * 1000 < timeout_ms:
        check_stop()
        for msg in get_recent_sms(since=since, sender=sender, contains=contains):
            code = extract_otp(msg.get("text", ""), length)
            if code:
                arrived = msg.get("time") or 0
                if arrived and arrived < called_at and not quiet:
                    age = int(called_at - arrived)
                    print("[otp] using a code that arrived %ds BEFORE this wait started "
                          "(grace_sec=%d). Pass grace_sec=0 if that is wrong." % (age, grace_sec))
                if not quiet and not msg.get("sender"):
                    print("[otp] the code came through SMS consent (the SMS itself was withheld)")
                _finish_consent()
                return code
        if not quiet and time.time() - beat >= 15:
            beat = time.time()
            print("[otp] waiting… %ds elapsed, nothing matched yet" % int(beat - start))
        sleep(1.0)

    if not quiet:
        _explain_otp_timeout(since, sender, contains, length, timeout_ms)
    return None


def _explain_otp_timeout(since, sender, contains, length, timeout_ms):
    """Say WHY the wait came back empty. A bare None cannot be told apart from a broken setup."""
    try:
        if not is_sms_capture_ready():
            print("[otp] timed out — SMS capture is not ready. Settings -> SMS & OTP on THIS "
                  "device, and grant the SMS permission.")
            return
        wider = get_recent_sms(since=since - 900, sender=sender, contains=contains)
        for msg in wider:
            code = extract_otp(msg.get("text", ""), length)
            if code:
                age = int(since - (msg.get("time") or 0))
                print("[otp] timed out after %ds — but a matching code arrived %ds before the "
                      "window opened. Raise grace_sec, or pass since=, if that was the one."
                      % (timeout_ms // 1000, max(0, age)))
                return
        if wider:
            print("[otp] timed out after %ds — %d message(s) seen, none contained a code matching "
                  "your filters. Check them with get_recent_sms()."
                  % (timeout_ms // 1000, len(wider)))
        else:
            consent = get_sms_consent_state()
            print("[otp] timed out after %ds — no SMS reached Far_Auto at all (SMS consent: %s). "
                  "Android 16+ withholds an OTP that ends in an SMS Retriever hash (11 characters, "
                  "e.g. 'MyApp.7yg474E48KQ') for 3 hours - call start_sms_consent() BEFORE requesting "
                  "the OTP. Otherwise check that it is a real SMS (not RCS/chat), and that the app "
                  "is not in the OEM's deep-sleep list." % (timeout_ms // 1000, consent))
    except Exception:
        pass


def clear_sms():
    """[SMS & OTP] Forget every buffered message. Does not delete anything from the phone's inbox - Far_Auto never modifies your SMS."""
    check_stop()
    try:
        bridge.clearSms()
    except Exception:
        pass

def clear_logs():
    """[Control & Lifecycle] Clear the dashboard console log buffer."""
    check_stop()
    bridge.clearLogs()

def get_screen_size():
    """[Screen Inspection] Returns [width, height] in pixels."""
    check_stop()
    res = bridge.getScreenSize()
    return [int(x) for x in res.split(",")]

def dump_tree():
    """[Screen Inspection] Accessibility tree as a dict rooted at "root"."""
    check_stop()
    return json.loads(bridge.dumpTree())

def get_interactable_elements():
    """[Screen Inspection] Flattened list of clickable/focusable/input nodes, with deep text resolved."""
    check_stop()
    return json.loads(bridge.getInteractableNodes())

def take_screenshot():
    """[Screenshots & Recording] Capture the screen; returns a base64 JPEG string (or None)."""
    check_stop()
    return bridge.takeScreenshot()

def screenshot_blocked(bounds=None):
    """[Screenshots & Recording] Is a screenshot of the screen - or of `bounds` ("l,t,r,b", e.g. a picture-in-picture window) - blocked, the way FLAG_SECURE content blocks it? Returns {"blocked": bool, "how": "no image" | "black" | "blank" | "visible"}; how="visible" means real pixels came back."""
    check_stop()
    shot = bridge.takeScreenshot()
    if not shot:
        return {"blocked": True, "how": "no image"}
    try:
        if bounds:
            l, t, r, b = [int(x) for x in str(bounds).split(",")]
            kind = bridge.screenshotRegionBlankKind(shot, l, t, r, b)
        else:
            kind = bridge.screenshotBlankKind(shot)
    except Exception:
        kind = ""
    return {"blocked": bool(kind), "how": str(kind) if kind else "visible"}

def output_path(suffix=".txt"):
    """[Files & Output] Path in Far_Auto/files named after this run - <script>_<time><suffix>, matching the run's log file so the two pair by name. Never overwrites: a taken name gets _2, _3."""
    base = os.path.join(files_dir, run_name)
    path = base + suffix
    n = 2
    while os.path.exists(path):
        path = "%s_%d%s" % (base, n, suffix)
        n += 1
    return path

def save_screenshot(filename=None):
    """[Screenshots & Recording] Capture and save into Far_Auto/files; returns the saved path or False. Named after the run (see output_path) unless you pass a filename."""
    check_stop()
    data = take_screenshot()
    if not data:
        return False
    try:
        # Saved into Far_Auto/files alongside screen recordings
        path = output_path(".jpg") if filename is None else os.path.join(files_dir, os.path.basename(filename))
        with open(path, "wb") as f:
            f.write(base64.b64decode(data))
        return path
    except Exception as e:
        print(f"Error saving screenshot: {e}")
        return False

def is_screen_record_ready():
    """[Screenshots & Recording] True once one-time screen-capture consent has been granted in Settings."""
    # True once the user has granted screen-capture consent via the
    # "Enable Screen Recording" button in Settings.
    check_stop()
    return bridge.isScreenRecordReady()

def is_recording():
    """[Screenshots & Recording] True while a screen recording is actively being written."""
    # True while a screen recording is actively being written.
    check_stop()
    return bridge.isScreenRecording()

def start_screen_record(filename=None):
    """[Screenshots & Recording] Start recording to an .mp4 in Far_Auto/files. Returns True on start. Named after the run (see output_path) unless you pass a filename."""
    # Records the screen to an .mp4 in the 'Far_Auto/files' folder.
    # Requires consent first (see is_screen_record_ready). Returns True on start.
    check_stop()
    if filename is None:
        filename = output_path(".mp4")
    return bridge.startScreenRecord(os.path.basename(filename))

def stop_screen_record():
    """[Screenshots & Recording] Stop the active recording; returns the saved file path (or None)."""
    # Stops the active recording and returns the saved file path (or None).
    check_stop()
    return bridge.stopScreenRecord()

def find_elements(resource_id=None, text=None, exact=False, desc=None):
    """[Screen Inspection] Nodes matching id / text / content-description. Case-insensitive substring by default; exact=True requires a full match. Multiple criteria are ANDed."""
    check_stop()
    res = bridge.findNodes(resource_id, text, desc, bool(exact))
    return json.loads(res)

def find_by_path(path):
    """[Screen Inspection] Resolve one element by its tree index path (e.g. "root/0/3/1" shown in the inspector / get_root). Returns the element dict (including its "children" subtree) or None. To loop a list, resolve the parent container and iterate its "children" (filter by class/clickable to skip headers) rather than incrementing indexes."""
    check_stop()
    if not path:
        return None
    res = bridge.getNodeByPath(str(path))
    if not res:
        return None
    try:
        return json.loads(res)
    except Exception:
        return None

def wait_for_element(resource_id=None, text=None, timeout_ms=5000, exact=False, desc=None):
    """[Screen Inspection] Poll until a matching node appears AND its position settles (bounds unchanged
    between two polls, so it isn't still animating/rendering), then return it — else None on timeout."""
    check_stop()
    start = time.time()
    last_bounds = None
    while (time.time() - start) * 1000 < timeout_ms:
        check_stop()
        found = find_elements(resource_id, text, exact, desc)
        el = found[0] if found else None
        if el:
            b = el.get('bounds')
            # Return only once the element held the same bounds across two consecutive polls — a node can
            # exist in the tree while it's still sliding in / the screen is still rendering, and tapping it
            # then misses or hits the wrong spot. Stable bounds means the animation has settled.
            if b and b == last_bounds:
                return el
            last_bounds = b
        else:
            last_bounds = None
        time.sleep(0.2)
    # Timed out waiting for it to settle — return the last match anyway (best effort) rather than nothing.
    found = find_elements(resource_id, text, exact, desc)
    return found[0] if found else None

def is_on_screen(element, screen=None):
    """[Screen Inspection] True if the element's center lies within the visible screen, so a tap will actually land on it. find_elements can return rows that are scrolled off-screen (still in the tree); tapping those silently misses. Pass screen=[width, height] (from get_screen_size) to avoid re-querying the size on every call inside a loop."""
    check_stop()
    if not element or 'bounds' not in element:
        return False
    try:
        b = [int(x) for x in element['bounds'].split(',')]
        cx = (b[0] + b[2]) / 2
        cy = (b[1] + b[3]) / 2
    except (ValueError, IndexError, AttributeError, TypeError):
        return False
    if screen is None:
        screen = get_screen_size()
    try:
        w, h = int(screen[0]), int(screen[1])
    except (ValueError, IndexError, TypeError):
        return True  # unknown screen size — don't block the tap
    return 0 <= cx <= w and 0 <= cy <= h

def click_element(element):
    """[Screen Inspection] Tap the center of an element returned by find_elements/wait_for_element."""
    if not element or 'bounds' not in element:
        return False
    # Never raise into user scripts (API contract) — a malformed/hand-built bounds string returns False.
    try:
        b = [int(x) for x in element['bounds'].split(',')]
        x = (b[0] + b[2]) / 2
        y = (b[1] + b[3]) / 2
    except (ValueError, IndexError, AttributeError, TypeError):
        return False
    return click(x, y)

def _settled_element(find_fn, timeout_s=2.5, interval=0.15):
    """Internal: resolve an element via find_fn() but only return it once its bounds are unchanged
    between two consecutive polls, i.e. it has finished animating into place. A node exists in the
    tree from the moment its view is created — tapping the bounds captured then can miss a view that
    is still sliding/scaling in. Returns the last match (best effort) if it never settles."""
    last_bounds = None
    el = None
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        check_stop()
        el = find_fn()
        if el:
            b = el.get('bounds')
            if b and b == last_bounds:
                return el
            last_bounds = b
        else:
            last_bounds = None
        sleep(interval)
    return el

def force_stop_app(package_name):
    """[Navigation & Apps] Open the app's App Info page and tap Force stop + confirm. Robust across OEMs: tries known button ids, case-insensitive text/content-description, and scrolls to reveal the button when it's below the fold."""
    check_stop()
    if not bridge.openAppSettings(package_name):
        return False

    # Resource ids vary by OEM, so text/content-description (case-insensitive) is the real workhorse.
    _ids = ("com.android.settings:id/force_stop_button", "com.android.settings:id/right_button")

    def _find_force_stop():
        for rid in _ids:
            found = find_elements(resource_id=rid)
            if found:
                return found[0]
        found = find_elements(text="force stop") or find_elements(desc="force stop")
        return found[0] if found else None

    # Poll while the App Info page renders.
    btn = None
    start = time.time()
    while (time.time() - start) * 1000 < 3000:
        check_stop()
        btn = _find_force_stop()
        if btn:
            break
        sleep(0.3)

    # On skins (Samsung/MIUI/etc.) the button sits below the fold — scroll down and retry.
    if not btn:
        for _ in range(6):
            check_stop()
            if not scroll("down"):
                break
            sleep(0.3)
            btn = _find_force_stop()
            if btn:
                break

    if not btn:
        return False

    btn_bounds = btn.get('bounds')

    # Locate the confirm-dialog button. Prefer the standard positive-button id, then fall back to
    # labels — some OEMs (Motorola) give the dialog buttons NO resource id. The App Info page's own
    # "Force stop" button stays on screen behind the dialog, so reject any candidate whose bounds match
    # the button we're tapping (it would otherwise be mistaken for the dialog).
    def _find_confirm(origin_bounds):
        found = find_elements(resource_id="android:id/button1")
        if found:
            return found[0]
        for label in ("OK", "Force stop anyway", "Force stop"):
            for e in find_elements(text=label, exact=True) or []:
                if e.get('bounds') != origin_bounds:
                    return e
        return None

    # Is the confirm dialog still up? Keyed on the positive-button id or the Cancel beside it — never
    # on the "Force stop" label, which also matches the App Info page's own button sitting behind the
    # dialog, so using that would make a closed dialog look open and re-tap forever.
    def _confirm_up():
        return bool(find_elements(resource_id="android:id/button1") or find_elements(text="Cancel", exact=True))

    # When we navigate here straight from the running app, the App Info page is still animating in and
    # a tap dispatched mid-transition is silently dropped — so the confirm dialog never opens. Re-tap
    # the Force stop button (re-resolving it each round) until the dialog actually appears.
    ok = None
    deadline = time.time() + 8
    while time.time() < deadline and not ok:
        check_stop()
        btn = _find_force_stop() or btn
        btn_bounds = btn.get('bounds')
        click_element(btn)
        for _ in range(5):
            sleep(0.25)
            check_stop()
            ok = _find_confirm(btn_bounds)
            if ok:
                break

    if not ok:
        return False

    # Tap confirm only once its bounds have STOPPED MOVING, then verify the dialog actually closed.
    # The button's node enters the tree when the dialog is created, well before its enter-animation
    # ends; tapping the bounds captured at first sight lands where the button WAS, not where it is.
    # One UI's dialog animation is slower and springier than AOSP's, which is why this missed almost
    # only on Samsung. Re-resolve and retry rather than reporting a success we never confirmed.
    for _ in range(3):
        check_stop()
        target = _settled_element(lambda: _find_confirm(btn_bounds)) or ok
        click_element(target)
        for _ in range(10):
            sleep(0.25)
            check_stop()
            if not _confirm_up():
                if _APP_SETTLE_SEC > 0:
                    sleep(_APP_SETTLE_SEC)  # let the dialog finish dismissing before the next call
                return True
    return False

def close_app_from_recents():
    """[Navigation & Apps] Open recents and swipe the current app away."""
    check_stop()
    press_recent()
    time.sleep(1)
    w, h = get_screen_size()
    # Swipe up to close the current app in recents
    return swipe(w // 2, h // 2, w // 2, h // 4, duration_ms=200)


def long_press(x, y, duration_ms=600):
    """[Gestures & Input] Press and hold at coordinates for duration_ms (context menus, drag handles)."""
    check_stop()
    return bridge.longPress(float(x), float(y), int(duration_ms))

def double_tap(x, y):
    """[Gestures & Input] Two quick taps at the given coordinates."""
    check_stop()
    return bridge.doubleTap(float(x), float(y))

def scroll(direction="down"):
    """[Gestures & Input] Scroll the first scrollable view on screen. direction: "down"/"up"/"left"/"right". Returns True if something scrolled."""
    check_stop()
    return bridge.scroll(str(direction))

def click_text(text, exact=False, timeout_ms=0):
    """[Gestures & Input] Find a node by text and tap its center. timeout_ms>0 waits for it to appear. Returns True if tapped, else False."""
    check_stop()
    if timeout_ms and timeout_ms > 0:
        el = wait_for_element(text=text, exact=exact, timeout_ms=timeout_ms)
    else:
        found = find_elements(text=text, exact=exact)
        el = found[0] if found else None
    return click_element(el) if el else False

def click_id(resource_id, exact=False, timeout_ms=0):
    """[Gestures & Input] Find a node by resource id and tap its center. timeout_ms>0 waits for it to appear. Returns True if tapped, else False."""
    check_stop()
    if timeout_ms and timeout_ms > 0:
        el = wait_for_element(resource_id=resource_id, exact=exact, timeout_ms=timeout_ms)
    else:
        found = find_elements(resource_id=resource_id, exact=exact)
        el = found[0] if found else None
    return click_element(el) if el else False

def scroll_until(text=None, resource_id=None, direction="down", max_swipes=10, exact=False, visible=True):
    """[Gestures & Input] Scroll in a direction until a matching node is on screen (or max_swipes reached). Returns the node or None. visible=False stops at the first match even if it is scrolled out of view."""
    # "Appears" has to mean ON SCREEN, not "is in the tree". A list keeps rows below the fold in
    # the accessibility tree, so matching on presence alone returned a node on the very first
    # check — before scrolling even once — and the caller then tapped an off-screen centre, which
    # silently misses. Same lesson as is_on_screen() and the Inspector's generated loops.
    check_stop()
    screen = get_screen_size() if visible else None
    swipes = max(0, int(max_swipes))
    offscreen = None
    for i in range(swipes + 1):          # N swipes means N+1 looks: check, swipe, check, …
        check_stop()
        for el in find_elements(resource_id=resource_id, text=text, exact=exact):
            if not visible or is_on_screen(el, screen):
                return el
            if offscreen is None:
                offscreen = el           # remember the best near-miss for the fallback below
        if i == swipes or not scroll(direction):
            break
        sleep(0.5)
    # Out of swipes with only off-screen matches: return one anyway. That is what this returned
    # before the visibility filter existed, and a script that only reads its text still works.
    return offscreen

def wait_for_text(text, exact=False, timeout_ms=5000):
    """[Screen Inspection] Poll until a node with the given text appears; returns it or None on timeout."""
    return wait_for_element(text=text, exact=exact, timeout_ms=timeout_ms)

def get_text(element):
    """[Screen Inspection] Text of an element, falling back to its content description then its descendants' text ("" if none)."""
    check_stop()
    if not element:
        return ""
    t = element.get("text") or element.get("desc")
    if t:
        return t
    for child in element.get("children", []) or []:
        r = get_text(child)
        if r:
            return r
    return ""

def get_all_text():
    """[Screen Inspection] Every non-empty text and content-description on the current screen, in tree order, de-duplicated. Use it to dump what's visible or to check a screen whose layout you don't know yet."""
    check_stop()
    out = []
    seen = set()
    stack = [get_root()]
    while stack:                       # iterative walk — a deep tree must not hit the recursion limit
        node = stack.pop()
        if not node:
            continue
        for key in ("text", "desc"):
            val = (node.get(key) or "").strip()
            if val and val not in seen:
                seen.add(val)
                out.append(val)
        children = node.get("children") or []
        stack.extend(reversed(children))   # reversed → children are visited in tree order
    return out

def get_package_version(package):
    """[Navigation & Apps] Version of an installed app: dict with version_name, version_code and installer — None if it is not installed. Reads the package manager, so it works with accessibility off and on a secure screen."""
    check_stop()
    raw = bridge.getPackageVersion(str(package))
    if not raw:
        return None
    try:
        return json.loads(raw)
    except Exception:
        return None

def get_current_package():
    """[Screen Inspection] Package name of the foreground app (or None)."""
    check_stop()
    return bridge.getCurrentPackage()

def toast(message, long=False):
    """[Device & Feedback] Show an on-screen toast message from the script (does not touch the target app)."""
    check_stop()
    return bridge.showToast(str(message), bool(long))

def wake_screen():
    """[Device & Feedback] Turn the device screen/display on (best effort). Does NOT unlock the keyguard. (Not for revealing auto-hiding video player controls — that's just a tap.)"""
    check_stop()
    return bridge.wakeScreen()

def is_screen_on():
    """[Device & Feedback] True if the display is currently on/interactive."""
    check_stop()
    return bridge.isScreenOn()

def set_dnd(on=True):
    """[Device & Feedback] Turn Do Not Disturb on (silence all interruptions) or off. Needs one-time "Do Not Disturb access" granted in Settings; returns False if that access isn't granted."""
    check_stop()
    return bridge.setDnd(bool(on))

def open_settings_screen(screen="settings"):
    """[Navigation & Apps] Open a system Settings screen: "developer" (Developer options), "accessibility", "wifi", "settings", or a raw "android.settings..." action. The same on every phone brand (an intent, not a walk through the menus). Returns True if it opened; settles like launch_app."""
    check_stop()
    return bool(bridge.openSettingsScreen(str(screen)))

def get_debug_settings():
    """[Device & Feedback] The debugging switches as the system holds them: {"developer_options", "usb_debugging", "wireless_debugging"}, each True/False (None if unreadable). Works on any screen - use it to prove a switch flipped in Settings really changed."""
    check_stop()
    try:
        return json.loads(str(bridge.getDebugSettings())) or {}
    except Exception:
        return {}

def is_dnd_on():
    """[Device & Feedback] True if Do Not Disturb is currently active."""
    check_stop()
    return bridge.isDndOn()

def is_airplane_mode_on():
    """[Device & Feedback] True if airplane (flight) mode is on, False if off, None if unreadable. Read from the system, so it proves a Quick Settings tile tap really took effect."""
    check_stop()
    return bridge.isAirplaneModeOn()

def sleep(seconds):
    """[Control & Lifecycle] Sleep for the given seconds while staying responsive to Stop (calls check_stop while waiting)."""
    end = time.time() + float(seconds)
    while time.time() < end:
        check_stop()
        time.sleep(0.1)

def set_app_settle(seconds):
    """[Control & Lifecycle] Set the auto-settle delay (seconds) applied after app launch / force-stop transitions so a following call doesn't fire mid-animation. Pass 0 to disable. Default 1.2."""
    global _APP_SETTLE_SEC
    check_stop()
    _APP_SETTLE_SEC = max(0.0, float(seconds))
    return _APP_SETTLE_SEC

def screen_contains(keywords, exact=False):
    """[Screen Inspection] True if any of the given keyword(s) appears on the current screen (in an element's text OR content-description). Pass a string or a list of strings; case-insensitive substring unless exact=True. Handy for popup / unexpected-state detection."""
    check_stop()
    if isinstance(keywords, str):
        keywords = [keywords]
    for kw in keywords or []:
        if not kw:
            continue
        if find_elements(text=kw, exact=exact) or find_elements(desc=kw, exact=exact):
            return True
    return False

def get_text_by(resource_id=None, text=None, exact=False, desc=None):
    """[Screen Inspection] Text of the FIRST element matching id / text / content-description ("" if none). One-shot convenience (find + get_text) — also works remotely via the RPC proxy, e.g. read a playback position by its id from another device."""
    check_stop()
    found = find_elements(resource_id=resource_id, text=text, exact=exact, desc=desc)
    return get_text(found[0]) if found else ""


# ---- Fleet (multi-device): the shared "notice board" (Option-1 event bus) ----
# Far_Auto runs one script per device. Each device keeps its own in-memory board; you ANNOUNCE an
# event (which writes your local board AND broadcasts to your peers) and READ your own board to see
# if ANY device reported it — a fast local read, no per-tap remote driving. A "peer" is a dict
# {"url": "http://ip:port", "token": "..."} (optional "name"). Call fleet_set_peers([...]) once at the
# top of your script. Like every automator call, these never raise into your script.
_fleet_peers = []

def _fleet_http(peer, path, method="GET", timeout=8):
    """Internal: one token-authed HTTP call to a peer's dashboard server (params go in the query string). Returns parsed JSON, raw text, or None on any failure."""
    import urllib.request
    try:
        base = (peer.get("url") or "").rstrip("/")
        token = peer.get("token") or ""
    except AttributeError:
        return None
    if not base:
        return None
    req = urllib.request.Request(base + path, headers={"X-Automator-Token": token}, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", "replace")
    except Exception:
        return None
    try:
        return json.loads(raw) if raw else {}
    except Exception:
        return raw

def fleet_set_peers(peers):
    """[Fleet (multi-device)] Register the peer devices to broadcast announcements to. Each peer = {"url":"http://ip:port","token":"..."} (optional "name"). Call once near the top of your script; you can safely include THIS device too. Returns the peer count."""
    global _fleet_peers
    check_stop()
    _fleet_peers = list(peers or [])
    return len(_fleet_peers)

def fleet_peers():
    """[Fleet (multi-device)] The peer list saved on THIS device (Fleet screen in the app, or the dashboard's device manager) as [{"id","name","url","token"}, ...]. Use `fleet_set_peers(fleet_peers())` instead of hard-coding addresses — then a DHCP lease change is fixed in one place in the UI, not in every script. Returns [] if none are saved."""
    check_stop()
    try:
        raw = bridge.fleetPeers()
    except Exception:
        return []
    if not raw:
        return []
    try:
        peers = json.loads(raw)
    except Exception:
        return []
    return peers if isinstance(peers, list) else []

def device_name():
    """[Fleet (multi-device)] This device's configured name (Settings → Device Name), else the hardware model."""
    check_stop()
    try:
        return bridge.deviceName()
    except Exception:
        return "device"

def fleet_announce(key, value=None):
    """[Fleet (multi-device)] Pin an event on the shared board — on THIS device AND every registered peer — so all devices can see that this device hit it. `value` defaults to this device's name (say WHICH device). Returns how many devices were notified."""
    check_stop()
    val = device_name() if value is None else str(value)
    frm = device_name()
    try:
        bridge.fleetSet(str(key), val, frm)   # this device's own board
    except Exception:
        pass
    import urllib.parse
    q = "?key=" + urllib.parse.quote(str(key)) + "&value=" + urllib.parse.quote(val) + "&from=" + urllib.parse.quote(frm)
    notified = 1
    for p in _fleet_peers:
        if _fleet_http(p, "/fleet/announce" + q, "POST") is not None:
            notified += 1
    return notified

def fleet_latest(key):
    """[Fleet (multi-device)] Read THIS device's board for `key` — returns the announced value (e.g. which device reported it) or None if nobody has. Poll this each loop to react to another device's event."""
    check_stop()
    try:
        raw = bridge.fleetGet(str(key))
    except Exception:
        raw = None
    if not raw:
        return None
    try:
        rec = json.loads(raw)
        return rec.get("value") if isinstance(rec, dict) else raw
    except Exception:
        return raw

def fleet_clear(key=None):
    """[Fleet (multi-device)] Clear the board (one key, or everything when key is None) on THIS device and every registered peer. Call at the start of a run so a stale note can't fire. Returns None."""
    check_stop()
    try:
        bridge.fleetClear(None if key is None else str(key))
    except Exception:
        pass
    import urllib.parse
    q = "" if key is None else ("?key=" + urllib.parse.quote(str(key)))
    for p in _fleet_peers:
        _fleet_http(p, "/fleet/clear" + q, "POST")
    return None


def fleet_local_ip():
    """[Fleet (multi-device)] This device's own LAN IP ("" if it can't be determined). Print it and compare it against the addresses in your peer list — a DHCP lease change silently invalidates a hard-coded peer IP and looks exactly like a network fault."""
    check_stop()
    return _fleet_local_ip()

def _fleet_local_ip():
    """Internal: the local interface address, via a UDP connect() that sends no packets."""
    import socket
    s = None
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.settimeout(0.5)
        s.connect(("8.8.8.8", 80))     # UDP: picks the outbound interface, transmits nothing
        return s.getsockname()[0]
    except Exception:
        return ""
    finally:
        if s is not None:
            try:
                s.close()
            except Exception:
                pass

def _fleet_probe(peer, path, method="GET", timeout=5):
    """Internal: one call to a peer that CLASSIFIES its failure instead of collapsing it to None.

    `_fleet_http` returns None for every failure mode, so a stale IP, a wrong token, a closed app
    and dropped packets are indistinguishable from a script — the exact ambiguity that cost a long
    debugging session. This keeps HTTPError/URLError apart and names the cause.

    Returns (code, body, kind, detail); `kind` is "" on success, else bad_peer / unauthorized /
    http_error / refused / timeout / dns / unreachable.
    """
    import socket
    import urllib.error
    import urllib.request
    try:
        base = (peer.get("url") or "").strip().rstrip("/")
        token = peer.get("token") or ""
    except AttributeError:
        return (0, "", "bad_peer", 'peer must be a dict like {"url": "http://ip:port", "token": "..."}')
    if not base:
        return (0, "", "bad_peer", 'peer is missing its "url"')
    if not base.lower().startswith(("http://", "https://")):
        base = "http://" + base
    req = urllib.request.Request(base + path, headers={"X-Automator-Token": token}, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return (getattr(resp, "status", None) or 200, resp.read().decode("utf-8", "replace"), "", "")
    except urllib.error.HTTPError as e:
        body = ""
        try:
            body = e.read().decode("utf-8", "replace")
        except Exception:
            pass
        if e.code == 401:
            return (401, body, "unauthorized",
                    "reached the device, but it rejected the token - copy the current token from that "
                    "phone's home screen (it is regenerated every time the server restarts)")
        return (e.code, body, "http_error", "device answered HTTP %s" % e.code)
    except urllib.error.URLError as e:
        reason = getattr(e, "reason", e)
        return (0, "", ) + _fleet_classify_reason(reason, timeout)
    except (socket.timeout, TimeoutError):
        return (0, "", "timeout", _fleet_timeout_detail(timeout))
    except Exception as e:
        return (0, "", "unreachable", "%s: %s" % (type(e).__name__, e))

def _fleet_timeout_detail(timeout):
    return ("no reply within %ss - packets are being dropped: Wi-Fi AP/client isolation, a different "
            "subnet, or a stale IP that now belongs to nothing" % timeout)

def _fleet_classify_reason(reason, timeout):
    """Internal: (kind, detail) for a URLError reason. Timeout is checked first — socket.timeout is
    an OSError too, so a looser check would swallow it."""
    import socket
    if isinstance(reason, (socket.timeout, TimeoutError)):
        return ("timeout", _fleet_timeout_detail(timeout))
    if isinstance(reason, ConnectionRefusedError):
        return ("refused", "connection refused - the address is live but nothing is listening on that "
                           "port (app closed, dashboard server off, or the wrong port)")
    if isinstance(reason, socket.gaierror):
        return ("dns", "cannot resolve that host name - use a plain ip:port")
    if isinstance(reason, OSError) and getattr(reason, "errno", None) in (65, 101, 113):
        return ("unreachable", "no route to that host - wrong subnet, or Wi-Fi is off")
    return ("unreachable", str(reason))

# Human-readable one-liner per failure kind, for the printed preflight report.
_FLEET_STATUS_LABEL = {
    "ok": "reachable, token accepted, board round-trip OK",
    "self": "this device (peer list includes itself)",
    "bad_peer": "malformed peer entry",
    "unauthorized": "wrong token",
    "http_error": "unexpected HTTP response",
    "refused": "nothing listening",
    "timeout": "no reply (dropped packets / stale IP)",
    "dns": "unresolvable host",
    "unreachable": "unreachable",
    "board_failed": "reachable, but the shared board did not accept the note",
}

def fleet_check_peers(peers=None, timeout=5, verbose=True, round_trip=True):
    """[Fleet (multi-device)] Preflight the fleet before a run: probe every peer's /status and do a real announce -> read-back -> clear round-trip, so a stale IP, a wrong token or a closed app is named instead of silently doing nothing. Prints a report (verbose=False to stay quiet) and returns {"ok", "local_ip", "device_name", "ready", "total", "peers":[...]} — gate your run on ["ok"]."""
    check_stop()
    plist = list(_fleet_peers if peers is None else (peers or []))
    me = device_name()
    mine = _fleet_local_ip()
    report = {"ok": False, "local_ip": mine, "device_name": me, "ready": 0, "total": len(plist), "peers": []}

    if verbose:
        print("Fleet preflight - this device: %s%s" % (me, (" (%s)" % mine) if mine else ""))
    if not plist:
        report["error"] = "no peers registered - call fleet_set_peers([...]) before checking"
        if verbose:
            print("  ! %s" % report["error"])
            print("Fleet preflight: NOT READY (0 peers)")
        return report

    import urllib.parse
    for i, peer in enumerate(plist):
        check_stop()
        try:
            url = (peer.get("url") or "").strip()
            label = (peer.get("name") or "").strip()
        except AttributeError:
            url, label = str(peer), ""
        row = {"url": url, "name": label, "ok": False, "status": "", "detail": "",
               "device_id": "", "device_name": "", "ms": 0}
        started = time.time()

        code, body, kind, detail = _fleet_probe(peer, "/status", "GET", timeout)
        row["ms"] = int((time.time() - started) * 1000)
        if kind:
            row["status"], row["detail"] = kind, detail
            if kind == "timeout" and mine and mine in url:
                row["detail"] += " (that IS this device's own address - the peer list is stale)"
            report["peers"].append(row)
            continue
        try:
            st = json.loads(body) if body else {}
        except Exception:
            st = {}
        if isinstance(st, dict):
            row["device_id"] = str(st.get("device_id") or "")
            row["device_name"] = str(st.get("device_name") or "")
            row["accessibility"] = bool(st.get("accessibility_enabled"))
        if not row["name"]:
            row["name"] = row["device_name"]

        if not round_trip:
            row["ok"], row["status"] = True, "ok"
            report["peers"].append(row)
            continue

        # Announce a unique probe note ON THE PEER ONLY (no local write), read it back, and see
        # whether it also landed on OUR board - which would mean this "peer" is this very device.
        key = "__fleet_check__"
        val = "%s|%d|%d" % (me, i, int(time.time() * 1000))
        q = "?key=" + urllib.parse.quote(key) + "&value=" + urllib.parse.quote(val) + "&from=" + urllib.parse.quote(me)
        _, _, kind, detail = _fleet_probe(peer, "/fleet/announce" + q, "POST", timeout)
        if kind:
            row["status"], row["detail"] = kind, detail or "announce failed"
            report["peers"].append(row)
            continue
        _, board, kind, detail = _fleet_probe(peer, "/fleet/board?key=" + urllib.parse.quote(key), "GET", timeout)
        landed = ""
        if not kind:
            try:
                rec = json.loads(board) if board else {}
                landed = rec.get("value", "") if isinstance(rec, dict) else ""
            except Exception:
                landed = ""
        is_self = False
        try:
            local = bridge.fleetGet(key)
            if local:
                rec = json.loads(local)
                is_self = (rec.get("value") if isinstance(rec, dict) else None) == val
        except Exception:
            is_self = False
        _fleet_probe(peer, "/fleet/clear?key=" + urllib.parse.quote(key), "POST", timeout)
        if is_self:
            try:
                bridge.fleetClear(key)
            except Exception:
                pass

        row["ms"] = int((time.time() - started) * 1000)
        if landed != val:
            row["status"] = "board_failed"
            row["detail"] = detail or "announced a note but could not read it back - the peer may be running an older build without /fleet/*"
        else:
            row["ok"] = True
            row["status"] = "self" if is_self else "ok"
            if is_self:
                row["detail"] = "this device - it will see its own announcements anyway"
        report["peers"].append(row)

    report["ready"] = sum(1 for r in report["peers"] if r["ok"])
    report["ok"] = report["ready"] == report["total"]

    seen = {}
    for r in report["peers"]:
        if r["device_id"]:
            seen.setdefault(r["device_id"], []).append(r["url"])
    report["duplicates"] = [u for urls in seen.values() if len(urls) > 1 for u in urls]

    if verbose:
        for r in report["peers"]:
            name = r["name"] or r["url"] or "?"
            where = "" if (not r["url"] or name == r["url"]) else "  " + r["url"]
            mark = "OK  " if r["ok"] else "FAIL"
            print("  %s %s%s  [%s, %dms]" % (mark, name, where, _FLEET_STATUS_LABEL.get(r["status"], r["status"]), r["ms"]))
            if r["detail"]:
                print("       -> %s" % r["detail"])
            if r["ok"] and r.get("accessibility") is False:
                print("       -> WARNING: its Accessibility Service is OFF - a script there will do nothing")
        if report["duplicates"]:
            print("  ! two peer entries point at the SAME device: %s" % ", ".join(report["duplicates"]))
        print("Fleet preflight: %d/%d peers ready - %s" % (report["ready"], report["total"], "READY" if report["ok"] else "NOT READY"))
    return report


# ---------------------------------------------------------------------------------------------
# Testing (testkit.py)
#
# Declared HERE as real functions rather than re-exported, because api_reference() only picks up
# objects whose __module__ is this module — a re-export would be invisible to the dashboard API
# Reference, the editor autocomplete and the MCP proxy, which is most of the point of adding them.
#
# These are the one deliberate carve-out from "no automator call raises into a user script":
# require(), fail_case() and skip_case() raise, but only as far as the enclosing `with test_case(...)`,
# which catches them. Outside a case there is nothing to catch, so they record nothing and simply
# return — a stray require() in an ordinary script must not kill it.
# ---------------------------------------------------------------------------------------------

TestFailed = testkit.TestFailed
CaseSkipped = testkit.CaseSkipped


def test_case(case_id, name=""):
    """[Testing] Open a reported test case: `with automator.test_case("PAY-101", "Checkout"):`."""
    check_stop()
    return testkit._CaseContext(case_id, name)


def step(name, screenshot=None):
    """[Testing] Label a phase inside a case, so a failing check says where it happened. screenshot=True: always picture this step's end in the report (even at level "normal"); False: never; None: set_screenshot_level decides."""
    check_stop()
    return testkit._StepContext(name, screenshot)

def set_step_screenshots(enabled=True):
    """[Testing] Screenshot at the end of every step for the report (on by default). Pass False to skip them in a long or timing-sensitive suite; failures are still captured."""
    check_stop()
    return testkit._set_step_shots(enabled)

def set_screenshot_level(level="every"):
    """[Testing] How many step screenshots the report gets: "every" (the end of every step - the default) or "normal" (only the steps that matter: one with a mark(), one opened with step(..., screenshot=True), and the screen each case ends on). Failures and attach_screenshot are always captured. Returns False for an unknown level."""
    check_stop()
    return testkit._set_shot_level(level)

def require(condition, message=""):
    """[Testing] Hard check: records it, and ends the case immediately when falsy."""
    check_stop()
    ok = testkit._record(bool(condition), message or "require")
    if not ok and testkit._in_case():
        raise testkit.TestFailed(message or "require failed")
    return ok


def check(condition, message=""):
    """[Testing] Soft check: records pass or fail and lets the script carry on."""
    check_stop()
    return testkit._record(bool(condition), message or "check")


def check_equal(actual, expected, message=""):
    """[Testing] Soft check that two values match; records both values when they do not."""
    check_stop()
    ok = actual == expected
    detail = None if ok else "expected %r, got %r" % (expected, actual)
    return testkit._record(ok, message or "check_equal", detail)


def fail_case(message="failed"):
    """[Testing] Record a failure and end the current case now."""
    check_stop()
    testkit._record(False, message)
    if testkit._in_case():
        raise testkit.TestFailed(message)
    return False


def skip_case(reason=""):
    """[Testing] End the current case as skipped — not a failure, and not a pass."""
    check_stop()
    if testkit._in_case():
        raise testkit.CaseSkipped(reason or "skipped")
    return False


def attach(name, text):
    """[Testing] Attach named text to the open case as evidence — a dump, a response, a value you want to see afterwards. Dicts and lists are written as JSON. Returns False outside a case."""
    check_stop()
    return testkit._attach_text(name, text)


def attach_screenshot(label="screenshot"):
    """[Testing] Capture the screen now and attach it to the open case, on a passing run as well as a failing one. Returns False outside a case or on a secure screen."""
    check_stop()
    return testkit._attach_screenshot(label)


def mark(target, label=""):
    """[Testing] Outline an element on this step's screenshot, with a label - e.g. where a watermark was seen. `target` is an element from find_elements() or "l,t,r,b" bounds; the box is drawn even if the element has gone by the time the step ends. Lasts until the step ends. Returns False outside a case."""
    check_stop()
    return testkit._mark(target, label)


# Display order for the dashboard API Reference sections; unknown groups sort to the
# end (still shown). Adding a new API function needs NO change here — just give it a
# docstring starting with a "[Group]" tag and it appears automatically.
_GROUP_ORDER = [
    "Gestures & Input",
    "Navigation & Apps",
    "Screen Inspection",
    "Screenshots & Recording",
    "Files & Output",
    "Toasts",
    "SMS & OTP",
    "Device & Feedback",
    "Control & Lifecycle",
    "Testing",
    "Fleet (multi-device)",
]


def api_reference():
    """Introspect this module and return the public automator API as a JSON string.

    Single source of truth for the dashboard's API Reference: every public function
    or class defined here is picked up automatically via reflection. Start a
    docstring with a ``[Group]`` tag to place the entry in a section; the remainder
    of that first line becomes the one-line description shown in the UI.
    """
    import sys
    import inspect
    mod = sys.modules[__name__]
    groups = {}
    for name, obj in vars(mod).items():
        if name.startswith("_") or name == "api_reference":
            continue
        is_fn = inspect.isfunction(obj) and getattr(obj, "__module__", None) == __name__
        is_cls = inspect.isclass(obj) and getattr(obj, "__module__", None) == __name__
        if not (is_fn or is_cls):
            continue
        summary = (inspect.getdoc(obj) or "").split("\n", 1)[0].strip()
        group = "Other"
        if summary.startswith("[") and "]" in summary:
            group = summary[1:summary.index("]")].strip()
            summary = summary[summary.index("]") + 1:].strip()
        args = str(inspect.signature(obj))[1:-1] if is_fn else ""
        groups.setdefault(group, []).append(
            {"name": name, "args": args, "desc": summary, "cls": is_cls}
        )

    def order(g):
        return (_GROUP_ORDER.index(g), "") if g in _GROUP_ORDER else (len(_GROUP_ORDER), g)

    out = [{"group": g, "fns": groups[g]} for g in sorted(groups, key=order)]
    return json.dumps(out)


def _external_call(name, args_json=None, kwargs_json=None):
    """Invoke any PUBLIC automator function by name for external callers (the MCP proxy / RPC).

    Gives MCP dynamic access to the whole API without a hand-maintained tool per function.
    Returns a JSON string: {"result": ...} on success or {"error": "..."} on failure. External
    calls are not part of a stoppable script run, so the per-run stop session is neutralised for
    the duration of the call and then restored (so a real run's Stop state is never disturbed).
    """
    global current_session, last_stopped_session
    fn = globals().get(name)
    if name.startswith("_") or name == "api_reference" or not callable(fn):
        return json.dumps({"error": "unknown or private function: %s" % name})
    try:
        args = json.loads(args_json) if args_json else []
        kwargs = json.loads(kwargs_json) if kwargs_json else {}
    except Exception as e:
        return json.dumps({"error": "bad arguments: %s" % e})
    if not isinstance(args, list):
        args = [args]
    if not isinstance(kwargs, dict):
        kwargs = {}
    saved = (current_session, last_stopped_session)
    current_session, last_stopped_session = 0, -1
    err = None
    result = None
    try:
        result = fn(*args, **kwargs)
    except ScriptStopped:
        err = "stopped"
    except Exception as e:
        err = str(e)
    finally:
        current_session, last_stopped_session = saved
    if err is not None:
        return json.dumps({"error": err})
    try:
        return json.dumps({"result": result})
    except (TypeError, ValueError):
        return json.dumps({"result": str(result)})
