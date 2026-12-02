"""Timing measurements: tree reads, finds and screenshots."""

import time

import automator as a

SETTINGS = "com.apple.Preferences"


def count(node):
    """Nodes in a tree."""
    total, stack = 0, [node]
    while stack:
        current = stack.pop()
        if not current:
            continue
        total += 1
        stack.extend(current.get("children") or [])
    return total


def time_tree(label, rounds=5):
    times, nodes = [], 0
    for _ in range(rounds):
        start = time.time()
        root = a.get_root()
        times.append(time.time() - start)
        nodes = count(root)
    times.sort()
    print("[measure] %-22s nodes=%-5d  min=%.2fs  median=%.2fs  max=%.2fs"
          % (label, nodes, times[0], times[len(times) // 2], times[-1]))
    return times[len(times) // 2], nodes


with a.test_case("MEASURE-1", "Tree read cost, light screen vs heavy list"):
    with a.step("Settings home (light)"):
        a.launch_app(SETTINGS)
        light_time, light_nodes = time_tree("settings home")

    with a.step("Settle on a static screen, measured before anything navigates away"):
        start = time.time()
        element = a.wait_for_element(text="Airplane Mode", timeout_ms=8000)
        print("[measure] settle on a static screen: %.2fs  found=%s"
              % (time.time() - start, bool(element)))

    with a.step("A long app list (heavy)"):
        found = a.scroll_until(text="Notifications", direction="down", max_swipes=8)
        if found and a.click_element(found):
            a.wait_for_element(text="Notification Style", timeout_ms=8000)
            a.scroll("down")
            heavy_time, heavy_nodes = time_tree("notifications list")
            print("[measure] heavy/light ratio: %.1fx time, %.1fx nodes"
                  % (heavy_time / max(light_time, 0.001), heavy_nodes / max(light_nodes, 1)))
        else:
            print("[measure] could not reach Notifications; heavy screen not measured")


with a.test_case("MEASURE-2", "wait_for_element's bounds-settled rule on iOS animation"):
    with a.step("Mid-animation: tap a row, then wait immediately"):
        a.click_text("Settings", exact=True)
        a.sleep(1.0)
        row = a.scroll_until(text="Battery", direction="up", max_swipes=6, exact=True)
        print("[measure] battery row found: %s" % bool(row))
        if row:
            a.click_element(row)
            start = time.time()
            element = a.wait_for_element(text="Battery", timeout_ms=8000)
            elapsed = time.time() - start
            print("[measure] settle straight after a push transition: %.2fs  found=%s"
                  % (elapsed, bool(element)))
            if element:
                first = element.get("bounds")
                time.sleep(1.0)
                again = a.find_elements(text="Battery")
                second = again[0].get("bounds") if again else None
                print("[measure] bounds at settle=%s  one second later=%s  stable=%s"
                      % (first, second, first == second))


with a.test_case("MEASURE-3", "Points, pixels, screenshot"):
    with a.step("Sizes"):
        size = a.get_screen_size()
        shot = a.take_screenshot()
        import base64
        import io
        from PIL import Image
        start = time.time()
        shot = a.take_screenshot()
        took = time.time() - start
        raw = base64.b64decode(shot) if shot else b""
        image = Image.open(io.BytesIO(raw))
        print("[measure] window points=%s  screenshot=%dx%d px  format=%s  bytes=%d  %.2fs"
              % (size, image.size[0], image.size[1], image.format, len(raw), took))
        print("[measure] scale: %.2fx" % (image.size[0] / float(size[0])))
