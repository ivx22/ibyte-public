"""Appium implementation of Backend."""

from __future__ import annotations

import base64

import json
import urllib.request
from typing import Any

from appium import webdriver
from appium.options.ios import XCUITestOptions
from selenium.webdriver.common.actions import interaction
from selenium.webdriver.common.actions.action_builder import ActionBuilder
from selenium.webdriver.common.actions.pointer_input import PointerInput

from .backend import Backend

DEFAULT_SERVER = "http://127.0.0.1:4723"

FIND_ATTRIBUTES = "type,label,rect,enabled,attribute/name,attribute/value,attribute/visible"


def _quote(value: str) -> str:
    """A string literal for an iOS predicate."""
    return '"%s"' % str(value).replace("\\", "\\\\").replace('"', '\\"')


def build_predicate(name=None, text=None, label=None, exact=False, types=None) -> str:
    """The iOS predicate for one find."""
    op = "==" if exact else "CONTAINS[c]"
    parts = []
    if name not in (None, ""):
        parts.append("name %s %s" % (op, _quote(name)))
    if text not in (None, ""):
        q = _quote(text)
        parts.append('(label %s %s OR ((label == nil OR label == "") AND value %s %s))'
                     % (op, q, op, q))
    if label not in (None, ""):
        parts.append("label %s %s" % (op, _quote(label)))
    if types:
        parts.append("type IN {%s}" % ", ".join(_quote(t) for t in types))
    return " AND ".join(parts)


class AppiumBackend(Backend):
    """Wraps one live Appium session."""

    def __init__(self, driver: Any, server_url: str | None = None):
        self._driver = driver
        self._owns_driver = False
        self._server = (server_url or "").rstrip("/")
        self._native_find = False
        try:
            driver.update_settings({
                "shouldUseCompactResponses": False,
                "elementResponseAttributes": FIND_ATTRIBUTES,
            })
            self._native_find = bool(self._server)
        except Exception:
            self._native_find = False

    # --- construction ---

    @classmethod
    def connect(cls, caps: dict, server_url: str = DEFAULT_SERVER) -> "AppiumBackend":
        """Create a new session from a capability dict and wrap it."""
        options = XCUITestOptions().load_capabilities(caps)
        driver = webdriver.Remote(server_url, options=options)
        backend = cls(driver, server_url)
        backend._owns_driver = True
        return backend


    def _pointer(self, move_ms: int = 0) -> ActionBuilder:
        """Selenium puts the move duration on the builder, not on move_to_location."""
        return ActionBuilder(
            self._driver,
            mouse=PointerInput(interaction.POINTER_TOUCH, "touch"),
            duration=int(move_ms),
        )

    def tap(self, x: float, y: float) -> None:
        actions = self._pointer()
        actions.pointer_action.move_to_location(int(x), int(y))
        actions.pointer_action.pointer_down()
        actions.pointer_action.pause(0.05)
        actions.pointer_action.pointer_up()
        actions.perform()

    def double_tap(self, x: float, y: float) -> None:
        actions = self._pointer()
        for _ in range(2):
            actions.pointer_action.move_to_location(int(x), int(y))
            actions.pointer_action.pointer_down()
            actions.pointer_action.pause(0.04)
            actions.pointer_action.pointer_up()
            actions.pointer_action.pause(0.06)
        actions.perform()

    def long_press(self, x: float, y: float, duration_ms: int = 1000) -> None:
        actions = self._pointer()
        actions.pointer_action.move_to_location(int(x), int(y))
        actions.pointer_action.pointer_down()
        actions.pointer_action.pause(duration_ms / 1000.0)
        actions.pointer_action.pointer_up()
        actions.perform()

    def swipe(self, x1: float, y1: float, x2: float, y2: float, duration_ms: int = 300,
              hold_ms: int = 0) -> None:
        actions = self._pointer(duration_ms)
        actions.pointer_action.move_to_location(int(x1), int(y1))
        actions.pointer_action.pointer_down()
        actions.pointer_action.pause(0.1)
        actions.pointer_action.move_to_location(int(x2), int(y2))
        if hold_ms:
            actions.pointer_action.pause(hold_ms / 1000.0)
        actions.pointer_action.pointer_up()
        actions.perform()

    # --- text ---

    def type_text(self, text: str, clear_first: bool = False) -> None:
        element = self._driver.switch_to.active_element
        if clear_first:
            element.clear()
        element.send_keys(text)

    # --- screen ---

    def source(self) -> dict:
        """Element tree as JSON."""
        return self._driver.execute_script("mobile: source", {"format": "json"})

    def find(self, name=None, text=None, label=None, exact=False, types=None) -> list[dict]:
        """One native query, every attribute in the same response."""
        if not self._native_find:
            raise NotImplementedError
        predicate = build_predicate(name, text, label, exact, types)
        if not predicate:
            return []
        url = "%s/session/%s/elements" % (self._server, self._driver.session_id)
        body = json.dumps({"using": "-ios predicate string", "value": predicate}).encode()
        request = urllib.request.Request(url, data=body,
                                         headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(request, timeout=60) as response:
            found = json.loads(response.read()).get("value") or []
        out = []
        for element in found:
            rect = element.get("rect") or {}
            value = element.get("attribute/value")
            out.append({
                "type": element.get("type") or "",
                "name": element.get("attribute/name") or "",
                "label": element.get("label") or "",
                "value": "" if value is None else str(value),
                "rect": {k: int(rect.get(k, 0)) for k in ("x", "y", "width", "height")},
                "enabled": bool(element.get("enabled")),
                "visible": bool(element.get("attribute/visible")),
            })
        return out

    def screenshot(self) -> bytes:
        return self._driver.get_screenshot_as_png()

    def window_size(self) -> tuple[int, int]:
        size = self._driver.get_window_size()
        return int(size["width"]), int(size["height"])

    def orientation(self) -> str:
        return self._driver.orientation

    def set_orientation(self, value: str) -> None:
        self._driver.orientation = value.upper()

    # --- apps ---

    def activate_app(self, bundle_id: str) -> None:
        self._driver.activate_app(bundle_id)

    def terminate_app(self, bundle_id: str) -> None:
        self._driver.terminate_app(bundle_id)

    def active_app(self) -> str | None:
        info = self._driver.execute_script("mobile: activeAppInfo")
        if isinstance(info, dict):
            return info.get("bundleId")
        return None

    def press_home(self) -> None:
        self._driver.execute_script("mobile: pressButton", {"name": "home"})

    # --- lock and screen recording ---

    def lock(self) -> None:
        self._driver.lock()

    def unlock(self) -> None:
        self._driver.unlock()

    def is_locked(self) -> bool:
        return bool(self._driver.is_locked())

    def start_recording(self, time_limit_sec: int = 1800) -> None:
        # Real iPhones need ffmpeg on the Mac; Appium streams the screen through it.
        self._driver.start_recording_screen(timeLimit=str(int(time_limit_sec)), videoType="libx264",
                                            videoQuality="medium", forceRestart=True)

    def stop_recording(self) -> bytes:
        return base64.b64decode(self._driver.stop_recording_screen() or "")

    # --- session ---

    def device_info(self) -> dict[str, Any]:
        caps = dict(self._driver.capabilities or {})
        width, height = self.window_size()
        return {
            "udid": caps.get("udid") or caps.get("appium:udid"),
            "name": caps.get("deviceName") or caps.get("appium:deviceName"),
            "os_version": caps.get("platformVersion"),
            "window_points": (width, height),
            "pixel_ratio": caps.get("pixelRatio"),
        }

    def quit(self) -> None:
        if self._owns_driver:
            self._driver.quit()
