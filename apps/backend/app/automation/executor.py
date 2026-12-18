"""Runs validated actions one at a time on a dedicated thread, with stop, failsafe and audit log."""

import asyncio
import base64
import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any
from urllib.parse import urlsplit

import comtypes

from app.automation import desktop
from app.automation.actions import (
    Action,
    ActionRecord,
    BrowserClick,
    BrowserNavigate,
    BrowserType,
    CaptureScreen,
    Click,
    DoubleClick,
    ElementTarget,
    FocusWindow,
    GetActiveWindow,
    Hotkey,
    InspectUiElements,
    ListWindows,
    MoveMouse,
    OpenApplication,
    Point,
    PressKey,
    Scroll,
    Target,
    TypeText,
    Wait,
    risk_of,
)
from app.automation.browser import Browser
from app.automation.desktop import ActionError, ActionStopped
from app.perception.capture import capture

log = logging.getLogger(__name__)
audit = logging.getLogger("openskydive.audit")


def _init_com() -> None:
    comtypes.CoInitializeEx(comtypes.COINIT_MULTITHREADED)  # type: ignore[no-untyped-call]


def audit_args(action: Action) -> dict[str, Any]:
    """Action arguments for the audit log, minus private content (typed text, full URLs)."""
    args = action.model_dump(exclude={"type"})
    if "text" in args:
        args["text"] = f"<{len(args['text'])} chars>"
    if "url" in args:
        args["url"] = urlsplit(args["url"]).hostname
    return args


class Executor:
    def __init__(self, browser_headless: bool = False) -> None:
        # One thread: UIA/COM and Playwright are thread-bound, and input must not interleave.
        self._pool = ThreadPoolExecutor(1, "automation", initializer=_init_com)
        self.stop_event = threading.Event()
        self._elements: list[Any] = []  # wrappers from the latest inspect_ui_elements
        self._browser = Browser(browser_headless)

    async def run(self, action: Action, action_id: str) -> ActionRecord:
        started_ms, t0 = int(time.time() * 1000), time.monotonic()
        result: dict[str, Any] | None = None
        error: str | None = None
        try:
            if self.stop_event.is_set():
                raise ActionStopped
            if isinstance(action, Wait):
                await self._wait(action.seconds)
                result = {"waited_s": action.seconds}
            else:
                loop = asyncio.get_running_loop()
                result = await loop.run_in_executor(self._pool, self._dispatch, action)
            status = "succeeded"
        except ActionStopped:
            status, error = "stopped", "Stopped by the user"
        except ActionError as e:
            status, error = "failed", str(e)
        except Exception as e:
            log.exception("Action %s crashed", action.type)
            status, error = "failed", f"{type(e).__name__}: {e}"[:300]
        record = ActionRecord(
            id=action_id,
            type=action.type,
            risk=risk_of(action.type),
            status=status,
            started_at=started_ms,
            duration_ms=round((time.monotonic() - t0) * 1000),
            result=result,
            error=error,
        )
        audit.info(
            "action id=%s type=%s risk=%s status=%s ms=%d args=%s error=%s",
            record.id, record.type, record.risk, record.status, record.duration_ms,
            audit_args(action), error,
        )  # fmt: skip
        return record

    async def _wait(self, seconds: float) -> None:
        deadline = time.monotonic() + seconds
        while (left := deadline - time.monotonic()) > 0:
            if self.stop_event.is_set():
                raise ActionStopped
            await asyncio.sleep(min(left, 0.1))

    def _dispatch(self, a: Action) -> dict[str, Any]:
        if risk_of(a.type) != "read":
            desktop.check_failsafe(self.stop_event)
        stop = self.stop_event
        match a:
            case CaptureScreen():
                frame = capture(a.monitor, a.max_width, 80)
                data = base64.b64encode(frame.jpeg).decode("ascii")
                return {"width": frame.width, "height": frame.height, "jpeg_base64": data}
            case GetActiveWindow():
                return desktop.active_window()
            case ListWindows():
                return desktop.list_windows()
            case InspectUiElements():
                result, self._elements = desktop.inspect_elements(
                    a.window_handle, a.max_elements, a.max_depth
                )
                return result
            case FocusWindow():
                return desktop.focus_window(a.window_handle, a.title_contains)
            case Click():
                x, y = self._point(a.target)
                desktop.guard_point(x, y)
                return desktop.click(x, y, button=a.button)
            case DoubleClick():
                x, y = self._point(a.target)
                desktop.guard_point(x, y)
                return desktop.click(x, y, double=True)
            case MoveMouse():
                return desktop.move(a.x, a.y)
            case Scroll():
                x, y = (a.target.x, a.target.y) if a.target else desktop.cursor_pos()
                desktop.guard_point(x, y)
                return desktop.scroll(x, y, a.amount)
            case TypeText():
                desktop.guard_keyboard()
                return desktop.type_text(a.text, stop)
            case PressKey():
                desktop.guard_keyboard()
                return desktop.press_key(a.key, a.presses)
            case Hotkey():
                desktop.guard_keyboard()
                return desktop.hotkey(a.keys)
            case OpenApplication():
                return desktop.open_application(a.name)
            case BrowserNavigate():
                return self._browser.navigate(a.url)
            case BrowserClick():
                return self._browser.click(a.selector)
            case BrowserType():
                return self._browser.type(a.selector, a.text, a.submit)
        raise ActionError(f"Unsupported action {a.type}")  # unreachable while Action is exhaustive

    def _point(self, target: Target) -> tuple[int, int]:
        if isinstance(target, Point):
            return target.x, target.y
        assert isinstance(target, ElementTarget)
        if target.element_id >= len(self._elements):
            raise ActionError(f"No element {target.element_id}; run inspect_ui_elements first")
        return desktop.element_center(self._elements[target.element_id])

    async def close(self) -> None:
        loop = asyncio.get_running_loop()
        await loop.run_in_executor(self._pool, self._browser.close)
        self._pool.shutdown(wait=False)
