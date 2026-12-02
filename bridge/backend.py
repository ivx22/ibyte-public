"""Backend interface."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any


class Backend(ABC):
    """The device surface the bridge needs."""

    # --- gestures (points) ---

    @abstractmethod
    def tap(self, x: float, y: float) -> None:
        """Single tap at a point."""

    @abstractmethod
    def double_tap(self, x: float, y: float) -> None:
        """Two taps in quick succession at a point."""

    @abstractmethod
    def long_press(self, x: float, y: float, duration_ms: int = 1000) -> None:
        """Press and hold at a point."""

    @abstractmethod
    def swipe(self, x1: float, y1: float, x2: float, y2: float, duration_ms: int = 300,
              hold_ms: int = 0) -> None:
        """Drag from one point to another over duration_ms."""

    # --- text ---

    @abstractmethod
    def type_text(self, text: str, clear_first: bool = False) -> None:
        """Type into whatever element currently has keyboard focus."""

    # --- screen ---

    @abstractmethod
    def source(self) -> dict:
        """Full element tree of the active application, as a nested dict."""

    def find(self, name: str | None = None, text: str | None = None,
             label: str | None = None, exact: bool = False,
             types: tuple[str, ...] | None = None) -> list[dict]:
        """Optional fast path: let the device run the query and return only matches."""
        raise NotImplementedError

    @abstractmethod
    def screenshot(self) -> bytes:
        """Screen as PNG bytes, at native pixel scale."""

    @abstractmethod
    def window_size(self) -> tuple[int, int]:
        """(width, height) of the window in points."""

    @abstractmethod
    def orientation(self) -> str:
        """'PORTRAIT' or 'LANDSCAPE'."""

    @abstractmethod
    def set_orientation(self, value: str) -> None:
        """Rotate to 'PORTRAIT' or 'LANDSCAPE'."""

    # --- apps ---

    @abstractmethod
    def activate_app(self, bundle_id: str) -> None:
        """Bring an installed app to the foreground, launching it if needed."""

    @abstractmethod
    def terminate_app(self, bundle_id: str) -> None:
        """Kill an app outright."""

    @abstractmethod
    def active_app(self) -> str | None:
        """Bundle ID of the app in the foreground, or None."""

    @abstractmethod
    def press_home(self) -> None:
        """Press the hardware/virtual home button."""

    # --- optional: lock and screen recording (the inspector uses them) ---

    def lock(self) -> None:
        """Lock the phone (screen off)."""
        raise NotImplementedError

    def unlock(self) -> None:
        """Wake the phone."""
        raise NotImplementedError

    def is_locked(self) -> bool:
        raise NotImplementedError

    def start_recording(self, time_limit_sec: int = 1800) -> None:
        """Start recording the screen (stops by itself after time_limit_sec)."""
        raise NotImplementedError

    def stop_recording(self) -> bytes:
        """Stop recording; returns the video (MP4) bytes."""
        raise NotImplementedError

    # --- session ---

    @abstractmethod
    def device_info(self) -> dict[str, Any]:
        """Whatever the backend knows about the device: udid, name, os version, scale."""

    @abstractmethod
    def quit(self) -> None:
        """End the session."""
