"""Smoke test: Settings opens, scrolls and taps."""

import automator as a

SETTINGS = "com.apple.Preferences"


with a.test_case("SPIKE-1", "Settings opens and its tree is readable"):
    with a.step("Launch Settings"):
        a.require(a.launch_app(SETTINGS), "Settings launched")
        a.require(a.get_current_package() == SETTINGS, "Settings is in the foreground")

    with a.step("Read the screen"):
        texts = a.get_all_text()
        print("[spike] %d strings on the first screen" % len(texts))
        print("[spike] every string: %s" % texts)
        a.require(len(texts) > 3, "the tree has readable text")

    with a.step("Find a known row"):
        row = a.wait_for_element(text="Airplane Mode", timeout_ms=8000)
        a.require(row is not None, "the Airplane Mode row was found")
        a.check_equal(bool(row and row.get("bounds")), True, "the row has bounds")


with a.test_case("SPIKE-2", "Scrolling and tapping work"):
    with a.step("Scroll to a row below the fold"):
        # Privacy & Security sits well down the first Settings screen on every model.
        found = a.scroll_until(text="Privacy", direction="down", max_swipes=8)
        a.require(found is not None, "scrolled to a row below the fold")

    with a.step("Open it"):
        a.require(a.click_text("Privacy"), "tapped the row")
        landed = a.wait_for_element(text="Location Services", timeout_ms=8000)
        a.check_equal(landed is not None, True, "the Privacy screen opened")

    with a.step("Back to the home screen"):
        a.press_home()


with a.test_case("SPIKE-3", "Points, pixels and screenshots"):
    with a.step("Compare window size to screenshot size"):
        size = a.get_screen_size()
        print("[spike] window size (points): %s" % size)
        shot = a.take_screenshot()
        a.require(bool(shot), "a screenshot came back")
        import base64
        import io
        from PIL import Image
        raw = base64.b64decode(shot)
        image = Image.open(io.BytesIO(raw))
        print("[spike] screenshot: %s %dx%d px, %d bytes"
              % (image.format, image.size[0], image.size[1], len(raw)))
        print("[spike] scale: %.2fx by width" % (image.size[0] / float(size[0])))
