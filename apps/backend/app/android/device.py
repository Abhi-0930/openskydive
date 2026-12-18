"""One connected Android phone: what is on screen, and the allowlisted ways to act on it."""

import re
import time
from dataclasses import dataclass
from typing import Any
from xml.etree import ElementTree

from app.android.adb import Adb, AdbError

MAX_ELEMENTS = 60
KEYCODES = {
    "back": "KEYCODE_BACK",
    "home": "KEYCODE_HOME",
    "recents": "KEYCODE_APP_SWITCH",
    "enter": "KEYCODE_ENTER",
    "delete": "KEYCODE_DEL",
    "tab": "KEYCODE_TAB",
    "escape": "KEYCODE_ESCAPE",
}
_BOUNDS = re.compile(r"\[(-?\d+),(-?\d+)\]\[(-?\d+),(-?\d+)\]")


class PhoneUnavailable(Exception):
    """The phone cannot be used right now (locked, disconnected); the message says what to do."""


@dataclass(frozen=True)
class Element:
    element_id: int
    text: str
    kind: str  # short class name, e.g. Button, EditText
    resource_id: str
    clickable: bool
    password: bool
    focused: bool
    bounds: tuple[int, int, int, int]  # left, top, right, bottom in phone pixels

    @property
    def center(self) -> tuple[int, int]:
        left, top, right, bottom = self.bounds
        return (left + right) // 2, (top + bottom) // 2

    def summary(self) -> dict[str, Any]:
        return {
            "element_id": self.element_id,
            "control_type": self.kind,
            "name": self.text,
            "resource_id": self.resource_id,
            "password": self.password,
        }


def parse_elements(xml: str) -> list[Element]:
    """uiautomator XML -> elements worth showing the model: clickable or carrying text."""
    root = ElementTree.fromstring(xml)
    out: list[Element] = []
    for node in root.iter("node"):
        a = node.attrib
        text = (a.get("text") or a.get("content-desc") or "").strip()
        clickable = a.get("clickable") == "true" or a.get("focusable") == "true"
        m = _BOUNDS.fullmatch(a.get("bounds", ""))
        if not m or not (clickable or text):
            continue
        left, top, right, bottom = (int(v) for v in m.groups())
        if right <= left or bottom <= top:
            continue
        out.append(
            Element(
                element_id=len(out),
                text=text[:80],
                kind=a.get("class", "").rsplit(".", 1)[-1],
                resource_id=a.get("resource-id", "").rsplit("/", 1)[-1],
                clickable=clickable,
                password=a.get("password") == "true",
                focused=a.get("focused") == "true",
                bounds=(left, top, right, bottom),
            )
        )
        if len(out) >= MAX_ELEMENTS:
            break
    return out


def quote_for_device_shell(text: str) -> str:
    """`adb shell` hands its arguments to the phone's shell: single-quote so nothing runs."""
    return "'" + text.replace("'", "'\\''") + "'"


def check_typeable(text: str) -> None:
    if not text.isascii() or any(not c.isprintable() for c in text):
        raise AdbError(
            "The phone can only be typed plain English letters, digits and symbols "
            "(no emoji, other scripts or line breaks)"
        )


class AndroidPhone:
    def __init__(self, adb: Adb, serial: str) -> None:
        self.adb, self.serial = adb, serial

    def _shell(self, *args: str, timeout: float = 15) -> str:
        return self.adb.run(["shell", *args], self.serial, timeout).decode(errors="replace")

    # --- eyes ---------------------------------------------------------------------------------

    def screenshot_png(self) -> bytes:
        png = self.adb.run(["exec-out", "screencap", "-p"], self.serial, timeout=20)
        if not png.startswith(b"\x89PNG"):
            raise AdbError("The phone did not return a screenshot")
        return png

    def screen_size(self) -> tuple[int, int]:
        out = self._shell("wm", "size")
        sizes = re.findall(r"(\d+)x(\d+)", out)  # "Override size" (if any) is listed last
        if not sizes:
            raise AdbError(f"Could not read the screen size: {out.strip()}")
        w, h = sizes[-1]
        return int(w), int(h)

    def elements(self) -> list[Element]:
        for attempt in range(2):  # uiautomator fails while the screen is animating; retry once
            out = self.adb.run(
                ["exec-out", "uiautomator", "dump", "/dev/tty"], self.serial, timeout=20
            ).decode(errors="replace")
            start, end = out.find("<?xml"), out.rfind("</hierarchy>")
            if start != -1 and end != -1:
                return parse_elements(out[start : end + len("</hierarchy>")])
            if attempt == 0:
                time.sleep(0.5)
        raise AdbError("Could not read the phone's screen elements")

    def front_app(self) -> str | None:
        out = self._shell("dumpsys", "activity", "activities")
        m = re.search(r"(?:topResumedActivity|mResumedActivity)[=:].*? ([\w.]+)/", out)
        return m.group(1) if m else None

    def locked(self) -> bool:
        out = self._shell("dumpsys", "window")
        return bool(
            re.search(r"(mDreamingLockscreen|isStatusBarKeyguard|mShowingLockscreen)=true", out)
        )

    def screen_on(self) -> bool:
        out = self._shell("dumpsys", "power")
        return "mWakefulness=Awake" in out or "Display Power: state=ON" in out

    def launcher_apps(self) -> list[str]:
        out = self._shell(
            "cmd", "package", "query-activities", "--brief",
            "-a", "android.intent.action.MAIN", "-c", "android.intent.category.LAUNCHER",
        )  # fmt: skip
        return sorted({m.group(1) for m in re.finditer(r"^\s*([\w.]+)/", out, re.MULTILINE)})

    def elements_or_none(self) -> list[Element] | None:
        """Elements, or None when the screen never settles (videos, animated feeds): uiautomator
        then reports "could not get idle state". Callers fall back to the screenshot alone."""
        try:
            return self.elements()
        except AdbError:
            return None

    def check_usable(self) -> None:
        if not self.screen_on():
            raise PhoneUnavailable("The phone's screen is off. Turn it on and unlock it.")
        if self.locked():
            raise PhoneUnavailable(
                "The phone is locked. Unlock it yourself; OpenSkydive never will."
            )

    # --- hands --------------------------------------------------------------------------------

    def tap(self, x: int, y: int) -> None:
        self._shell("input", "tap", str(x), str(y))

    def long_press(self, x: int, y: int) -> None:
        self._shell("input", "swipe", str(x), str(y), str(x), str(y), "700")

    def swipe(self, x1: int, y1: int, x2: int, y2: int) -> None:
        self._shell("input", "swipe", str(x1), str(y1), str(x2), str(y2), "300")

    def type_text(self, text: str) -> None:
        check_typeable(text)
        # `input text` reads %s as a space; quoting stops the phone's shell interpreting anything.
        self._shell("input", "text", quote_for_device_shell(text.replace(" ", "%s")))

    def press_key(self, key: str) -> None:
        self._shell("input", "keyevent", KEYCODES[key])

    def open_app(self, package: str) -> None:
        if package not in self.launcher_apps():
            raise AdbError(f"No app {package!r} on the phone's home screen")
        self._shell("monkey", "-p", package, "-c", "android.intent.category.LAUNCHER", "1")
