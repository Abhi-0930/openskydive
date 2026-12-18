"""WebSocket message protocol: the single source of truth.

Every message is an envelope ``{type, id, ts, payload}``. TypeScript types for the desktop app
are generated from these models (see ``app.schemas.export``); never edit those by hand.
"""

import time
from typing import Annotated, Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter

from app.perception.capture import Monitor
from app.perception.windows import ActiveWindow

PROTOCOL_VERSION = 1


def _new_id() -> str:
    return uuid4().hex


def _now_ms() -> int:
    return int(time.time() * 1000)


class _Model(BaseModel):
    # Defaults are always serialized, so mark them required in the schema: TS gets `type: "ping"`.
    model_config = ConfigDict(extra="forbid", json_schema_serialization_defaults_required=True)


class _Envelope(_Model):
    id: str = Field(default_factory=_new_id, min_length=1, max_length=64)
    ts: int = Field(default_factory=_now_ms, description="Unix epoch milliseconds")


class EmptyPayload(_Model):
    pass


# --- client -> server -------------------------------------------------------------------------


class HelloPayload(_Model):
    token: str = Field(max_length=256)
    protocol_version: int
    client: str = Field(max_length=64)


class Hello(_Envelope):
    """First message on every connection; carries the session token (kept out of the URL/logs)."""

    type: Literal["hello"] = "hello"
    payload: HelloPayload


class Ping(_Envelope):
    type: Literal["ping"] = "ping"
    payload: EmptyPayload = EmptyPayload()


class TaskCancelPayload(_Model):
    task_id: str = Field(min_length=1, max_length=64)


class TaskCancel(_Envelope):
    type: Literal["task.cancel"] = "task.cancel"
    payload: TaskCancelPayload


class PermissionSetPayload(_Model):
    screen_capture: bool


class PermissionSet(_Envelope):
    type: Literal["permission.set"] = "permission.set"
    payload: PermissionSetPayload


class MonitorsList(_Envelope):
    type: Literal["monitors.list"] = "monitors.list"
    payload: EmptyPayload = EmptyPayload()


class CaptureOptions(_Model):
    monitor: int = Field(default=1, ge=0, description="0 = all monitors, 1.. = one display")
    max_width: int = Field(default=1280, ge=320, le=3840)
    quality: int = Field(default=70, ge=30, le=95)


class ScreenCapture(_Envelope):
    type: Literal["screen.capture"] = "screen.capture"
    payload: CaptureOptions


class StreamOptions(CaptureOptions):
    interval_ms: int = Field(default=2000, ge=250, le=60000)


class ScreenStreamStart(_Envelope):
    type: Literal["screen.stream.start"] = "screen.stream.start"
    payload: StreamOptions


class ScreenStreamStop(_Envelope):
    type: Literal["screen.stream.stop"] = "screen.stream.stop"
    payload: EmptyPayload = EmptyPayload()


# --- server -> client -------------------------------------------------------------------------


class PermissionStatePayload(_Model):
    screen_capture: bool


class PermissionState(_Envelope):
    """Sent after welcome and after every permission.set."""

    type: Literal["permission.state"] = "permission.state"
    payload: PermissionStatePayload


class MonitorsPayload(_Model):
    monitors: list[Monitor]


class Monitors(_Envelope):
    type: Literal["monitors"] = "monitors"
    payload: MonitorsPayload


class ScreenFramePayload(_Model):
    monitor: Monitor
    width: int
    height: int
    mime: Literal["image/jpeg"] = "image/jpeg"
    data: str = Field(description="Base64-encoded image")
    captured_at: int = Field(description="Unix epoch milliseconds")
    active_window: ActiveWindow | None
    reply_to: str | None = Field(default=None, description="screen.capture id; null for streams")


class ScreenFrame(_Envelope):
    type: Literal["screen.frame"] = "screen.frame"
    payload: ScreenFramePayload


class WelcomePayload(_Model):
    server_version: str
    protocol_version: int
    session_id: str


class Welcome(_Envelope):
    type: Literal["welcome"] = "welcome"
    payload: WelcomePayload


class PongPayload(_Model):
    ping_id: str


class Pong(_Envelope):
    type: Literal["pong"] = "pong"
    payload: PongPayload


ErrorCode = Literal[
    "unauthorized",
    "handshake_timeout",
    "invalid_message",
    "already_authenticated",
    "unknown_task",
    "protocol_mismatch",
    "permission_denied",
    "invalid_monitor",
    "capture_failed",
]


class ErrorPayload(_Model):
    code: ErrorCode
    message: str
    reply_to: str | None = None


class ServerError(_Envelope):
    type: Literal["error"] = "error"
    payload: ErrorPayload


class TaskProgressPayload(_Model):
    task_id: str
    status: Literal["pending", "running", "succeeded", "failed", "cancelled"]
    message: str = ""


class TaskProgress(_Envelope):
    type: Literal["task.progress"] = "task.progress"
    payload: TaskProgressPayload


ClientMessage = Annotated[
    Hello
    | Ping
    | TaskCancel
    | PermissionSet
    | MonitorsList
    | ScreenCapture
    | ScreenStreamStart
    | ScreenStreamStop,
    Field(discriminator="type"),
]
ServerMessage = Annotated[
    Welcome | Pong | ServerError | TaskProgress | PermissionState | Monitors | ScreenFrame,
    Field(discriminator="type"),
]

client_message_adapter: TypeAdapter[ClientMessage] = TypeAdapter(ClientMessage)


class Protocol(_Model):
    """Schema-export root only: groups both directions so TS gets named unions."""

    client: ClientMessage
    server: ServerMessage
