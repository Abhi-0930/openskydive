"""WebSocket message protocol: the single source of truth.

Every message is an envelope ``{type, id, ts, payload}``. TypeScript types for the desktop app
are generated from these models (see ``app.schemas.export``); never edit those by hand.
"""

import time
from typing import Annotated, Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter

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


# --- server -> client -------------------------------------------------------------------------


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


ClientMessage = Annotated[Hello | Ping | TaskCancel, Field(discriminator="type")]
ServerMessage = Annotated[Welcome | Pong | ServerError | TaskProgress, Field(discriminator="type")]

client_message_adapter: TypeAdapter[ClientMessage] = TypeAdapter(ClientMessage)


class Protocol(_Model):
    """Schema-export root only: groups both directions so TS gets named unions."""

    client: ClientMessage
    server: ServerMessage
