"""What the model may decide each step, and what each step records."""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.android.actions import PhoneAction
from app.automation.actions import (
    ActionRecord,
    BrowserClick,
    BrowserNavigate,
    BrowserType,
    Click,
    DoubleClick,
    FocusWindow,
    Hotkey,
    MoveMouse,
    OpenApplication,
    PressKey,
    Scroll,
    TypeText,
    Wait,
)

# Observation (screenshot, windows, UI elements) is automatic; the model only gets acting actions.
AgentAction = Annotated[
    FocusWindow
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


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", json_schema_serialization_defaults_required=True)


class AgentDecision(_Model):
    """The model's JSON output for one step (also its constrained-decoding schema)."""

    previous_step_succeeded: bool | None = Field(
        description="Did the screen now show what the previous step expected? null on step 1"
    )
    verification_note: str = Field(description="What on screen proves it, briefly")
    done: bool = Field(description="True only when the task is visibly complete")
    final_message: str = Field(description="When done: a one-sentence result for the user")
    plan: list[str] = Field(max_length=10, description="Remaining steps, short")
    actions: list[AgentAction] = Field(
        max_length=5, description="Next 0-5 actions; batch them when confident"
    )
    expectation: str = Field(description="What the screen should show after these actions")
    expected_text: str = Field(
        description="Exact short text that should then be visible (e.g. '42'); empty if none"
    )
    consequential: bool = Field(
        description="True if the actions send, post, delete, buy, or cannot be undone"
    )


class AgentStep(_Model):
    index: int
    active_window: str | None
    screen_changed: bool | None = Field(description="Since the previous step; null on step 1")
    previous_step_succeeded: bool | None
    text_verified: bool | None = Field(
        description="Was the previous step's expected text found on screen? null = not checked"
    )
    verification_note: str
    plan: list[str]
    expectation: str
    actions: list[ActionRecord]
    confirmed: bool | None = Field(description="null when no confirmation was needed")
    model_ms: int


class PhoneDecision(AgentDecision):
    """Same shape; only the phone's action allowlist is offered."""

    actions: list[PhoneAction] = Field(  # type: ignore[assignment]  # narrowed on purpose
        max_length=5, description="Next 0-5 actions; batch them when confident"
    )


TaskOutcome = Literal["succeeded", "failed", "cancelled"]
