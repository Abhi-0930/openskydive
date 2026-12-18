"""Mouse, keyboard, window and UI Automation operations. Call only from the automation thread."""

import ctypes
import logging
import os
import threading
import time
from ctypes import wintypes
from dataclasses import asdict
from typing import Any

from pywinauto import Desktop, keyboard, mouse

from app.automation.actions import APPLICATIONS
from app.perception.windows import get_active_window

log = logging.getLogger(__name__)
user32 = ctypes.windll.user32
# Private handle: its argtypes cannot clash with the ones pywinauto declares on windll.user32.
_u32 = ctypes.WinDLL("user32")
_u32.WindowFromPoint.argtypes = [wintypes.POINT]
_u32.WindowFromPoint.restype = wintypes.HWND
_u32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
_u32.GetAncestor.restype = wintypes.HWND
_u32.GetForegroundWindow.restype = wintypes.HWND

OWN_WINDOW_TITLE = "OpenSkydive"  # the desktop app's window title (index.html <title>)

_SEND_KEYS_SPECIAL = set("{}+^%~()")
_KEY_CODES = {
    "enter": "ENTER", "tab": "TAB", "esc": "ESC", "backspace": "BACKSPACE", "delete": "DELETE",
    "space": "SPACE", "insert": "INSERT", "up": "UP", "down": "DOWN", "left": "LEFT",
    "right": "RIGHT", "home": "HOME", "end": "END", "pageup": "PGUP", "pagedown": "PGDN",
    **{f"f{i}": f"F{i}" for i in range(1, 13)},
}  # fmt: skip
_MODIFIER_VK = {"ctrl": "VK_CONTROL", "alt": "VK_MENU", "shift": "VK_SHIFT", "win": "VK_LWIN"}
# Only elements a user could act on or read; skips layout panes and invisible containers.
_INTERESTING = {
    "Button", "Edit", "Hyperlink", "MenuItem", "CheckBox", "RadioButton", "ComboBox", "ListItem",
    "TabItem", "TreeItem", "Text", "Document", "Slider", "SplitButton", "DataItem", "Menu",
}  # fmt: skip


class ActionError(Exception):
    """The action could not be carried out; the message is shown to the user."""


class ActionStopped(Exception):
    """Emergency stop (button, shortcut or failsafe corner)."""


def _root_title(hwnd: int | None) -> str:
    if not hwnd:
        return ""
    root = _u32.GetAncestor(hwnd, 2) or hwnd  # GA_ROOT: top-level window
    buf = ctypes.create_unicode_buffer(256)
    user32.GetWindowTextW(root, buf, 256)
    return buf.value


def guard_keyboard() -> None:
    """Never send keys to OpenSkydive itself (e.g. its own Approve or Allow controls)."""
    if _root_title(_u32.GetForegroundWindow()) == OWN_WINDOW_TITLE:
        raise ActionError("OpenSkydive is the active window; focus the target application first")


def guard_point(x: int, y: int) -> None:
    if _root_title(_u32.WindowFromPoint(wintypes.POINT(x, y))) == OWN_WINDOW_TITLE:
        raise ActionError("That point is on OpenSkydive's own window, which cannot be operated")


def cursor_pos() -> tuple[int, int]:
    pt = wintypes.POINT()
    user32.GetCursorPos(ctypes.byref(pt))
    return pt.x, pt.y


def check_failsafe(stop: threading.Event) -> None:
    """Shoving the mouse into the top-left corner of the primary display stops automation."""
    if stop.is_set():
        raise ActionStopped
    x, y = cursor_pos()
    if x <= 0 and y <= 0:
        stop.set()
        raise ActionStopped


def move(x: int, y: int) -> dict[str, Any]:
    mouse.move(coords=(x, y))
    return {"cursor": cursor_pos()}


def click(x: int, y: int, button: str = "left", double: bool = False) -> dict[str, Any]:
    (mouse.double_click if double else mouse.click)(button=button, coords=(x, y))
    return {"clicked": [x, y], "button": button}


def scroll(x: int | None, y: int | None, amount: int) -> dict[str, Any]:
    coords = cursor_pos() if x is None or y is None else (x, y)
    mouse.scroll(coords=coords, wheel_dist=amount)
    return {"at": coords, "amount": amount}


def type_text(text: str, stop: threading.Event) -> dict[str, Any]:
    escaped = "".join(f"{{{c}}}" if c in _SEND_KEYS_SPECIAL else c for c in text)
    # Type in small chunks so an emergency stop takes effect mid-text.
    chunk: list[str] = []
    for token in _split_escaped(escaped):
        chunk.append(token)
        if len(chunk) >= 16:
            _send(chunk, stop)
            chunk = []
    _send(chunk, stop)
    return {"typed_chars": len(text)}


def _split_escaped(s: str) -> list[str]:
    out, i = [], 0
    while i < len(s):
        n = 3 if s[i] == "{" else 1  # "{x}" escapes are three characters
        out.append(s[i : i + n])
        i += n
    return out


def _send(tokens: list[str], stop: threading.Event) -> None:
    if not tokens:
        return
    if stop.is_set():
        raise ActionStopped
    keyboard.send_keys(
        "".join(tokens), with_spaces=True, with_tabs=True, with_newlines=True, pause=0.005
    )


def press_key(key: str, presses: int) -> dict[str, Any]:
    keyboard.send_keys(f"{{{_KEY_CODES[key]} {presses}}}", pause=0.02)
    return {"key": key, "presses": presses}


def hotkey(keys: list[str]) -> dict[str, Any]:
    *mods, key = keys
    main = f"{{{_KEY_CODES[key]}}}" if key in _KEY_CODES else key
    down = "".join(f"{{{_MODIFIER_VK[m]} down}}" for m in mods)
    up = "".join(f"{{{_MODIFIER_VK[m]} up}}" for m in reversed(mods))
    try:
        keyboard.send_keys(down + main, pause=0.02)
    finally:
        keyboard.send_keys(up, pause=0.02)  # never leave a modifier stuck down
    return {"keys": keys}


def active_window() -> dict[str, Any]:
    w = get_active_window()
    return {"window": asdict(w) if w else None}


def list_windows() -> dict[str, Any]:
    windows = []
    for w in Desktop(backend="uia").windows():
        title = w.window_text()
        if not title or not w.is_visible():
            continue
        r = w.rectangle()
        windows.append(
            {
                "handle": w.handle,
                "title": title,
                "process_id": w.process_id(),
                "rect": [r.left, r.top, r.width(), r.height()],
            }
        )
    return {"windows": windows}


def find_window(handle: int | None, title_contains: str | None) -> Any:
    if handle is not None:
        if not user32.IsWindow(handle):
            raise ActionError(f"No window with handle {handle}")
        return Desktop(backend="uia").window(handle=handle).wrapper_object()
    needle = (title_contains or "").lower()
    matches = [w for w in Desktop(backend="uia").windows() if needle in w.window_text().lower()]
    if not matches:
        raise ActionError(f"No window title contains {title_contains!r}")
    return matches[0]


def focus_window(handle: int | None, title_contains: str | None) -> dict[str, Any]:
    w = find_window(handle, title_contains)
    if w.window_text() == OWN_WINDOW_TITLE:
        raise ActionError("OpenSkydive's own window cannot be operated")
    w.set_focus()
    time.sleep(0.1)
    if user32.GetForegroundWindow() != w.handle:
        raise ActionError("Windows did not bring the window to the front")
    return {"focused": {"handle": w.handle, "title": w.window_text()}}


def inspect_elements(
    handle: int | None, max_elements: int, max_depth: int
) -> tuple[dict[str, Any], list[Any]]:
    """Breadth-first walk of a window's UIA tree. Returns the result and the element wrappers."""
    root = find_window(handle or user32.GetForegroundWindow(), None)
    elements: list[dict[str, Any]] = []
    wrappers: list[Any] = []
    frontier, depth = [root], 0
    deadline = time.monotonic() + 5  # big apps (browsers) have huge trees
    truncated = False
    while frontier and depth < max_depth:
        next_frontier = []
        for node in frontier:
            for child in node.children():
                next_frontier.append(child)
                info = child.element_info
                r = info.rectangle
                if info.control_type not in _INTERESTING or r.width() <= 0 or r.height() <= 0:
                    continue
                if len(elements) >= max_elements or time.monotonic() > deadline:
                    truncated = True
                    break
                wrappers.append(child)
                elements.append(
                    {
                        "element_id": len(elements),
                        "name": info.name,
                        "control_type": info.control_type,
                        "automation_id": info.automation_id,
                        "enabled": info.enabled,
                        "rect": [r.left, r.top, r.width(), r.height()],
                    }
                )
            if truncated:
                break
        if truncated:
            break
        frontier, depth = next_frontier, depth + 1
    result = {
        "window": {"handle": root.handle, "title": root.window_text()},
        "elements": elements,
        "truncated": truncated,
    }
    return result, wrappers


def element_center(wrapper: Any) -> tuple[int, int]:
    try:
        r = wrapper.rectangle()
        visible = wrapper.is_visible()
        top = wrapper.top_level_parent().handle
    except Exception as e:  # COM errors when the element is gone
        raise ActionError("Element no longer exists; inspect again") from e
    if not visible or r.width() <= 0 or r.height() <= 0:
        raise ActionError("Element is not visible; inspect again")
    x, y = r.left + r.width() // 2, r.top + r.height() // 2
    at_point = _u32.GetAncestor(_u32.WindowFromPoint(wintypes.POINT(x, y)), 2)  # GA_ROOT
    if at_point and top and at_point != top:
        raise ActionError("The element is covered by another window; focus its window first")
    return x, y


def open_application(name: str) -> dict[str, Any]:
    before = {w.handle for w in Desktop(backend="uia").windows()}
    os.startfile(APPLICATIONS[name])  # fixed allowlist value; never user or model text
    # Windows' foreground lock usually opens apps launched by a background process *behind* other
    # windows; find the new window and bring it forward so keyboard input reaches it.
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        time.sleep(0.25)
        new = [
            w
            for w in Desktop(backend="uia").windows()
            if w.handle not in before and w.window_text() and w.window_text() != OWN_WINDOW_TITLE
        ]
        if new:
            try:
                new[0].set_focus()
            except Exception:
                log.warning("Could not focus the new %s window", name)
            return {
                "launched": name,
                "window": {"handle": new[0].handle, "title": new[0].window_text()},
            }
    return {"launched": name, "window": None}  # e.g. it was already open
