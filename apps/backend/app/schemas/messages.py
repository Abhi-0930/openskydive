"""WebSocket message protocol: the single source of truth.

Every message is an envelope ``{type, id, ts, payload}``. TypeScript types for the desktop app
are generated from these models (see ``app.schemas.export``); never edit those by hand.
"""

import time
from typing import Annotated, Any, Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter

from app.agent.models import AgentStep
from app.android.actions import PhoneAction
from app.automation.actions import Action, ActionRecord, ActionStatus
from app.models.base import ModelInfo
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
    """Fields left null are unchanged."""

    screen_capture: bool | None = None
    automation: bool | None = None
    phone: bool | None = None
    cloud: bool | None = None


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


class ScreenWatchStartPayload(_Model):
    monitor: int = Field(default=1, ge=0)
    interval_ms: int = Field(default=1000, ge=250, le=10000)


class ScreenWatchStart(_Envelope):
    """Event-driven perception: report screen changes without sending images or calling a model."""

    type: Literal["screen.watch.start"] = "screen.watch.start"
    payload: ScreenWatchStartPayload


class ScreenWatchStop(_Envelope):
    type: Literal["screen.watch.stop"] = "screen.watch.stop"
    payload: EmptyPayload = EmptyPayload()


class ScreenStreamStop(_Envelope):
    type: Literal["screen.stream.stop"] = "screen.stream.stop"
    payload: EmptyPayload = EmptyPayload()


class ModelsList(_Envelope):
    type: Literal["models.list"] = "models.list"
    payload: EmptyPayload = EmptyPayload()


class ModelSelectPayload(_Model):
    name: str = Field(min_length=1, max_length=200)


class ModelSelect(_Envelope):
    type: Literal["model.select"] = "model.select"
    payload: ModelSelectPayload


class VisionAskPayload(_Model):
    question: str = Field(min_length=1, max_length=2000)
    monitor: int = Field(default=1, ge=0)
    max_width: int = Field(default=1024, ge=320, le=2048)


class VisionAsk(_Envelope):
    """Capture the screen and ask the selected model about it. Cancel with task.cancel(id)."""

    type: Literal["vision.ask"] = "vision.ask"
    payload: VisionAskPayload


class ActionRunPayload(_Model):
    actions: list[Action] = Field(min_length=1, max_length=50)


class ActionRun(_Envelope):
    """Run actions in order; stops at the first one that does not succeed."""

    type: Literal["action.run"] = "action.run"
    payload: ActionRunPayload


class AutomationStop(_Envelope):
    """Emergency stop: abort running actions and revoke the automation permission."""

    type: Literal["automation.stop"] = "automation.stop"
    payload: EmptyPayload = EmptyPayload()


class TaskStartPayload(_Model):
    instruction: str = Field(min_length=1, max_length=2000)
    max_steps: int = Field(default=12, ge=1, le=30)
    device: str = Field(
        default="desktop", description='"desktop" or a phone serial', max_length=100
    )


class TaskStart(_Envelope):
    """Start an agent task. Its id is this message's id; cancel with task.cancel."""

    type: Literal["task.start"] = "task.start"
    payload: TaskStartPayload


class TaskConfirmReplyPayload(_Model):
    request_id: str
    approved: bool


class TaskConfirmReply(_Envelope):
    type: Literal["task.confirm.reply"] = "task.confirm.reply"
    payload: TaskConfirmReplyPayload


class VoiceDevicesList(_Envelope):
    type: Literal["voice.devices.list"] = "voice.devices.list"
    payload: EmptyPayload = EmptyPayload()


class VoiceListenStartPayload(_Model):
    device: int | None = Field(default=None, description="Input device index; null = default")


class VoiceListenStart(_Envelope):
    """Push-to-talk pressed: start recording (and stop any speech playing)."""

    type: Literal["voice.listen.start"] = "voice.listen.start"
    payload: VoiceListenStartPayload


class VoiceListenStop(_Envelope):
    """Push-to-talk released: stop recording and transcribe."""

    type: Literal["voice.listen.stop"] = "voice.listen.stop"
    payload: EmptyPayload = EmptyPayload()


class VoiceSpeakPayload(_Model):
    text: str = Field(min_length=1, max_length=2000)
    device: int | None = None


class VoiceSpeak(_Envelope):
    type: Literal["voice.speak"] = "voice.speak"
    payload: VoiceSpeakPayload


class VoiceStopSpeaking(_Envelope):
    type: Literal["voice.stop_speaking"] = "voice.stop_speaking"
    payload: EmptyPayload = EmptyPayload()


class PhoneDevicesList(_Envelope):
    type: Literal["phone.devices.list"] = "phone.devices.list"
    payload: EmptyPayload = EmptyPayload()


class PhonePairPayload(_Model):
    """Android 11+ Wireless debugging: 'Pair device with pairing code' shows these."""

    host: str = Field(pattern=r"^[\w.:-]{1,100}$")
    pair_port: int = Field(ge=1, le=65535)
    code: str = Field(pattern=r"^\d{6}$")
    connect_port: int = Field(ge=1, le=65535, description="The port on the Wireless debugging page")


class PhonePair(_Envelope):
    type: Literal["phone.pair"] = "phone.pair"
    payload: PhonePairPayload


class PhoneSerialPayload(_Model):
    serial: str = Field(min_length=1, max_length=100)


class PhoneCapture(_Envelope):
    """Screenshot plus element list of a phone (needs phone permission)."""

    type: Literal["phone.capture"] = "phone.capture"
    payload: PhoneSerialPayload


class PhoneActionRunPayload(_Model):
    serial: str = Field(min_length=1, max_length=100)
    actions: list[PhoneAction] = Field(min_length=1, max_length=20)


class PhoneActionRun(_Envelope):
    """Phone action console; results come back as action.result / action.done."""

    type: Literal["phone.action.run"] = "phone.action.run"
    payload: PhoneActionRunPayload


# --- server -> client -------------------------------------------------------------------------


class PermissionStatePayload(_Model):
    screen_capture: bool
    automation: bool
    phone: bool
    cloud: bool = Field(description="Screenshots may be sent to the cloud model")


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


class PhoneDevice(_Model):
    serial: str
    state: str = Field(description='"device" = ready; "unauthorized" = tap Allow on the phone')
    model: str


class PhoneDevicesPayload(_Model):
    available: bool = Field(description="False when adb is not installed")
    error: str | None = None
    devices: list[PhoneDevice]


class PhoneDevices(_Envelope):
    type: Literal["phone.devices"] = "phone.devices"
    payload: PhoneDevicesPayload


class PhoneElement(_Model):
    element_id: int
    control_type: str
    name: str
    resource_id: str
    password: bool


class PhoneFramePayload(_Model):
    serial: str
    width: int
    height: int
    data: str = Field(description="Base64 JPEG")
    front_app: str | None
    elements: list[PhoneElement]


class PhoneFrame(_Envelope):
    type: Literal["phone.frame"] = "phone.frame"
    payload: PhoneFramePayload


class ScreenChangedPayload(_Model):
    active_window: str | None
    window_changed: bool
    change: float = Field(description="Mean grey-level difference vs the last report (0-255)")
    captured_at: int = Field(description="Unix epoch milliseconds")


class ScreenChanged(_Envelope):
    type: Literal["screen.changed"] = "screen.changed"
    payload: ScreenChangedPayload


class TaskThinkingPayload(_Model):
    task_id: str
    chars: int = Field(description="Characters of the model's reply generated so far")


class TaskThinking(_Envelope):
    type: Literal["task.thinking"] = "task.thinking"
    payload: TaskThinkingPayload


class ModelsPayload(_Model):
    available: bool = Field(description="False when Ollama is not reachable")
    error: str | None = None
    models: list[ModelInfo]
    selected: str | None


class Models(_Envelope):
    """Reply to models.list and model.select."""

    type: Literal["models"] = "models"
    payload: ModelsPayload


class VisionDeltaPayload(_Model):
    request_id: str
    text: str


class VisionDelta(_Envelope):
    """Raw model output as it streams (JSON text); the parsed result follows in vision.answer."""

    type: Literal["vision.delta"] = "vision.delta"
    payload: VisionDeltaPayload


class VisionResult(_Model):
    """What the model is asked to return (also used as its JSON output schema)."""

    answer: str
    observations: list[str]


class VisionAnswerPayload(VisionResult):
    request_id: str
    model: str
    duration_ms: int
    image_width: int
    image_height: int


class VisionAnswer(_Envelope):
    type: Literal["vision.answer"] = "vision.answer"
    payload: VisionAnswerPayload


class ActionResultPayload(_Model):
    batch_id: str
    record: ActionRecord


class ActionResult(_Envelope):
    type: Literal["action.result"] = "action.result"
    payload: ActionResultPayload


class AudioDevice(_Model):
    index: int
    name: str


class VoiceDevicesPayload(_Model):
    inputs: list[AudioDevice]
    outputs: list[AudioDevice]
    default_input: int | None
    default_output: int | None


class VoiceDevices(_Envelope):
    type: Literal["voice.devices"] = "voice.devices"
    payload: VoiceDevicesPayload


class VoiceStatePayload(_Model):
    listening: bool
    speaking: bool


class VoiceState(_Envelope):
    type: Literal["voice.state"] = "voice.state"
    payload: VoiceStatePayload


class VoiceTranscriptPayload(_Model):
    text: str
    language: str
    audio_ms: int
    transcribe_ms: int
    truncated: bool = Field(description="Recording hit the 30 s limit")


class VoiceTranscript(_Envelope):
    type: Literal["voice.transcript"] = "voice.transcript"
    payload: VoiceTranscriptPayload


class TaskStepPayload(_Model):
    task_id: str
    step: AgentStep


class TaskStep(_Envelope):
    type: Literal["task.step"] = "task.step"
    payload: TaskStepPayload


class TaskConfirmPayload(_Model):
    task_id: str
    request_id: str
    actions: list[dict[str, Any]] = Field(description="Desktop or phone actions, as proposed")
    reason: str = Field(description="What the agent expects these actions to do")
    window: str | None = Field(description="The window (desktop) or phone the actions are for")


class TaskConfirm(_Envelope):
    """The agent wants to run these actions; reply with task.confirm.reply within 2 minutes."""

    type: Literal["task.confirm"] = "task.confirm"
    payload: TaskConfirmPayload


class ActionDonePayload(_Model):
    batch_id: str
    status: ActionStatus


class ActionDone(_Envelope):
    type: Literal["action.done"] = "action.done"
    payload: ActionDonePayload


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
    "model_unavailable",
    "model_unsupported",
    "model_error",
    "busy",
    "voice_error",
    "phone_error",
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
    | ScreenStreamStop
    | ScreenWatchStart
    | ScreenWatchStop
    | ModelsList
    | ModelSelect
    | VisionAsk
    | ActionRun
    | AutomationStop
    | TaskStart
    | TaskConfirmReply
    | VoiceDevicesList
    | VoiceListenStart
    | VoiceListenStop
    | VoiceSpeak
    | VoiceStopSpeaking
    | PhoneDevicesList
    | PhonePair
    | PhoneCapture
    | PhoneActionRun,
    Field(discriminator="type"),
]
ServerMessage = Annotated[
    Welcome
    | Pong
    | ServerError
    | TaskProgress
    | PermissionState
    | Monitors
    | ScreenFrame
    | Models
    | VisionDelta
    | VisionAnswer
    | ActionResult
    | ActionDone
    | TaskStep
    | TaskConfirm
    | VoiceDevices
    | VoiceState
    | VoiceTranscript
    | ScreenChanged
    | TaskThinking
    | PhoneDevices
    | PhoneFrame,
    Field(discriminator="type"),
]

client_message_adapter: TypeAdapter[ClientMessage] = TypeAdapter(ClientMessage)


class Protocol(_Model):
    """Schema-export root only: groups both directions so TS gets named unions."""

    client: ClientMessage
    server: ServerMessage
