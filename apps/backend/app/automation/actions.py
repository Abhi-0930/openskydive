"""The allowlisted action set. Every action is a typed model; anything else fails validation.

There is deliberately no shell, script, file or arbitrary-process action.
"""

from typing import Annotated, Any, Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

# Fixed launch targets (resolved by Windows "App Paths"); not user- or model-extendable.
APPLICATIONS: dict[str, str] = {
    "notepad": "notepad.exe",
    "calculator": "calc.exe",
    "paint": "mspaint.exe",
    "explorer": "explorer.exe",
    "edge": "msedge.exe",
    "vscode": "code.exe",  # Visual Studio Code, if installed (registered in App Paths)
}

NAMED_KEYS = (
    "enter", "tab", "esc", "backspace", "delete", "space", "insert",
    "up", "down", "left", "right", "home", "end", "pageup", "pagedown",
    "f1", "f2", "f3", "f4", "f5", "f6", "f7", "f8", "f9", "f10", "f11", "f12",
)  # fmt: skip
NamedKey = Literal[NAMED_KEYS]  # type: ignore[valid-type]
MODIFIERS = ("ctrl", "alt", "shift", "win")

Coord = Annotated[int, Field(ge=-32768, le=32767)]  # virtual-desktop pixels; can be negative


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", json_schema_serialization_defaults_required=True)


class Point(_Model):
    x: Coord
    y: Coord


class ElementTarget(_Model):
    """An element from this session's latest inspect_ui_elements result."""

    element_id: int = Field(ge=0)


Target = Point | ElementTarget


class CaptureScreen(_Model):
    type: Literal["capture_screen"] = "capture_screen"
    monitor: int = Field(default=1, ge=0)
    max_width: int = Field(default=1280, ge=320, le=3840)


class GetActiveWindow(_Model):
    type: Literal["get_active_window"] = "get_active_window"


class ListWindows(_Model):
    type: Literal["list_windows"] = "list_windows"


class InspectUiElements(_Model):
    type: Literal["inspect_ui_elements"] = "inspect_ui_elements"
    window_handle: int | None = Field(default=None, description="Default: foreground window")
    max_elements: int = Field(default=150, ge=1, le=500)
    max_depth: int = Field(default=12, ge=1, le=30)


class FocusWindow(_Model):
    type: Literal["focus_window"] = "focus_window"
    window_handle: int | None = None
    title_contains: str | None = Field(default=None, min_length=1, max_length=200)

    @model_validator(mode="after")
    def _exactly_one(self) -> "FocusWindow":
        if (self.window_handle is None) == (self.title_contains is None):
            raise ValueError("give exactly one of window_handle or title_contains")
        return self


class Click(_Model):
    type: Literal["click"] = "click"
    target: Target
    button: Literal["left", "right", "middle"] = "left"


class DoubleClick(_Model):
    type: Literal["double_click"] = "double_click"
    target: Target


class MoveMouse(_Model):
    type: Literal["move_mouse"] = "move_mouse"
    x: Coord
    y: Coord


class Scroll(_Model):
    type: Literal["scroll"] = "scroll"
    target: Point | None = Field(default=None, description="Default: current cursor position")
    amount: int = Field(ge=-20, le=20, description="Wheel notches; positive scrolls up")


class TypeText(_Model):
    type: Literal["type_text"] = "type_text"
    text: str = Field(min_length=1, max_length=5000)


class PressKey(_Model):
    type: Literal["press_key"] = "press_key"
    key: NamedKey
    presses: int = Field(default=1, ge=1, le=20)


class Hotkey(_Model):
    type: Literal["hotkey"] = "hotkey"
    keys: list[str] = Field(min_length=2, max_length=4, description='e.g. ["ctrl", "s"]')

    @field_validator("keys")
    @classmethod
    def _modifiers_then_key(cls, keys: list[str]) -> list[str]:
        keys = [k.lower() for k in keys]
        *mods, key = keys
        if not mods or any(m not in MODIFIERS for m in mods) or len(set(mods)) != len(mods):
            raise ValueError(f"all but the last key must be distinct modifiers {MODIFIERS}")
        if not (len(key) == 1 and key.isascii() and key.isalnum()) and key not in NAMED_KEYS:
            raise ValueError("last key must be a letter, digit or named key")
        return keys


class Wait(_Model):
    type: Literal["wait"] = "wait"
    seconds: float = Field(ge=0.05, le=30)


class OpenApplication(_Model):
    type: Literal["open_application"] = "open_application"
    name: Literal[tuple(APPLICATIONS)]  # type: ignore[valid-type]


def _http_url(url: str) -> str:
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise ValueError("only http(s) URLs are allowed")
    return url


class BrowserNavigate(_Model):
    type: Literal["browser_navigate"] = "browser_navigate"
    url: str = Field(max_length=2000)

    _check_url = field_validator("url")(_http_url)


class BrowserClick(_Model):
    type: Literal["browser_click"] = "browser_click"
    selector: str = Field(min_length=1, max_length=500, description="Playwright selector")


class BrowserType(_Model):
    type: Literal["browser_type"] = "browser_type"
    selector: str = Field(min_length=1, max_length=500)
    text: str = Field(max_length=5000)
    submit: bool = False


Action = Annotated[
    CaptureScreen
    | GetActiveWindow
    | ListWindows
    | InspectUiElements
    | FocusWindow
    | Click
    | DoubleClick
    | MoveMouse
    | Scroll
    | TypeText
    | PressKey
    | Hotkey
    | Wait
    | OpenApplication
    | BrowserNavigate
    | BrowserClick
    | BrowserType,
    Field(discriminator="type"),
]

Risk = Literal["read", "input", "launch"]
# shortcut: risk is reported, not yet enforced beyond the automation permission; Phase 5 adds
# per-action confirmation for model-proposed "input"/"launch" actions.
RISK: dict[str, Risk] = {
    "capture_screen": "read",
    "get_active_window": "read",
    "list_windows": "read",
    "inspect_ui_elements": "read",
    "wait": "read",
    "open_application": "launch",
    "browser_navigate": "launch",
}


def risk_of(action_type: str) -> Risk:
    return RISK.get(action_type, "input")


ActionStatus = Literal["succeeded", "failed", "stopped"]


class ActionRecord(_Model):
    id: str
    type: str
    risk: Risk
    status: ActionStatus
    started_at: int = Field(description="Unix epoch milliseconds")
    duration_ms: int
    result: dict[str, Any] | None = None
    error: str | None = None
