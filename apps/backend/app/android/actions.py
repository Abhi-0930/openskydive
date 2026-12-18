"""The phone action allowlist. No shell, installs, files, settings or intents: only these."""

from typing import Annotated, Literal

from pydantic import Field

from app.automation.actions import ElementTarget, Point, Wait, _Model

PhoneTarget = Point | ElementTarget  # Point = screenshot pixels (the agent maps them to the phone)


class PhoneTap(_Model):
    type: Literal["tap"] = "tap"
    target: PhoneTarget


class PhoneLongPress(_Model):
    type: Literal["long_press"] = "long_press"
    target: PhoneTarget


class PhoneSwipe(_Model):
    """Swipe across the middle of the screen; 'up' scrolls content down (like a finger flick)."""

    type: Literal["swipe"] = "swipe"
    direction: Literal["up", "down", "left", "right"]


class PhoneTypeText(_Model):
    type: Literal["type_text"] = "type_text"
    text: str = Field(min_length=1, max_length=1000, description="Plain ASCII; no line breaks")


class PhonePressKey(_Model):
    type: Literal["press_key"] = "press_key"
    key: Literal["back", "home", "recents", "enter", "delete", "tab", "escape"]


class PhoneOpenApp(_Model):
    type: Literal["open_app"] = "open_app"
    package: str = Field(pattern=r"^[A-Za-z][\w]*(\.[A-Za-z_][\w]*)+$", max_length=200)


PhoneAction = Annotated[
    PhoneTap | PhoneLongPress | PhoneSwipe | PhoneTypeText | PhonePressKey | PhoneOpenApp | Wait,
    Field(discriminator="type"),
]


def phone_needs_confirmation(action: PhoneAction) -> bool:
    """Rule-based part of confirmation (the model's 'consequential' flag is checked separately)."""
    return isinstance(action, PhoneOpenApp) or (
        isinstance(action, PhonePressKey) and action.key in ("enter", "delete")
    )
