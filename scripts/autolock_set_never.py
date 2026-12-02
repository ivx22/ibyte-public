"""Set Auto-Lock to Never."""

import automator as a
from runner.preflight import ensure_autolock_never

with a.test_case("SANITY-LOCK-SET", "Auto-Lock is set to Never"):
    ensure_autolock_never(a, "com.apple.Preferences")
    a.press_home()
