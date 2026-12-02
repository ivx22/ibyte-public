"""Sanity: is Auto-Lock set to Never?"""

import automator as a
from runner.preflight import find_autolock, open_display_settings
from runner.sanity import autolock_ok

SETTINGS = "com.apple.Preferences"
FIX = "Set it on the phone: Settings > Display & Brightness > Auto-Lock > Never, then run again."

with a.test_case("SANITY-LOCK", "Auto-Lock is set to Never"):
    with a.step("Open Settings > Display & Brightness"):
        open_display_settings(a, close_settings=lambda: a.bridge._backend.terminate_app(SETTINGS))

    with a.step("Read the Auto-Lock row"):
        tree, value = find_autolock(a)
        print("[sanity] Auto-Lock: %s" % value)
        a.require(value is not None, "the Auto-Lock row was read")
        if not autolock_ok(value):
            print("[sanity] Auto-Lock is %s. %s" % (value, FIX))
        a.check_equal(autolock_ok(value), True, "Auto-Lock is Never (it is %s)" % value)

    with a.step("Leave Settings"):
        a.press_home()
