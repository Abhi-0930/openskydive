import asyncio
import hmac
import logging
import re
from collections.abc import Awaitable, Callable
from uuid import uuid4

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from pydantic import BaseModel, ValidationError

from app import __version__
from app.api.screen import ScreenSession
from app.api.vision import VisionSession
from app.config import Settings
from app.schemas.messages import (
    PROTOCOL_VERSION,
    ClientMessage,
    ErrorCode,
    ErrorPayload,
    Hello,
    ModelSelect,
    ModelsList,
    MonitorsList,
    PermissionSet,
    Ping,
    Pong,
    PongPayload,
    ScreenCapture,
    ScreenStreamStart,
    ScreenStreamStop,
    ServerError,
    TaskCancel,
    VisionAsk,
    Welcome,
    WelcomePayload,
    client_message_adapter,
)

log = logging.getLogger(__name__)
router = APIRouter()

# Browsers always send Origin. Allow the Electron renderer (file:// in production, the Vite dev
# server on localhost in development). Non-browser clients send none and still need the token.
_ALLOWED_ORIGIN = re.compile(r"^(file://|http://(localhost|127\.0\.0\.1)(:\d+)?)$")

CLOSE_UNAUTHORIZED = 4401
CLOSE_FORBIDDEN_ORIGIN = 4403
CLOSE_HANDSHAKE_TIMEOUT = 4408


class _HandshakeFailed(Exception):
    def __init__(self, code: ErrorCode, message: str, close_code: int) -> None:
        super().__init__(message)
        self.code, self.message, self.close_code = code, message, close_code


async def _send(ws: WebSocket, msg: BaseModel) -> None:
    await ws.send_text(msg.model_dump_json())


def _error(code: ErrorCode, message: str, reply_to: str | None = None) -> ServerError:
    return ServerError(payload=ErrorPayload(code=code, message=message, reply_to=reply_to))


async def _receive(ws: WebSocket) -> ClientMessage:
    """Receive and validate one client message. Raises ValidationError on bad input."""
    msg = await ws.receive()
    if msg["type"] == "websocket.disconnect":
        raise WebSocketDisconnect(msg.get("code", 1000))
    text = msg.get("text")
    if text is None:
        text = "<binary>"  # binary frames are not part of the protocol; fail validation below
    return client_message_adapter.validate_json(text)


async def _handshake(ws: WebSocket, settings: Settings) -> None:
    try:
        msg = await asyncio.wait_for(_receive(ws), timeout=settings.handshake_timeout_s)
    except TimeoutError:
        raise _HandshakeFailed(
            "handshake_timeout", "No hello received", CLOSE_HANDSHAKE_TIMEOUT
        ) from None
    except ValidationError:
        raise _HandshakeFailed(
            "unauthorized", "First message must be a valid hello", CLOSE_UNAUTHORIZED
        ) from None
    if not isinstance(msg, Hello):
        raise _HandshakeFailed("unauthorized", "First message must be hello", CLOSE_UNAUTHORIZED)
    expected = settings.auth_token.get_secret_value().encode()
    if not hmac.compare_digest(msg.payload.token.encode(), expected):
        raise _HandshakeFailed("unauthorized", "Invalid token", CLOSE_UNAUTHORIZED)
    if msg.payload.protocol_version != PROTOCOL_VERSION:
        raise _HandshakeFailed(
            "protocol_mismatch",
            f"Server speaks protocol {PROTOCOL_VERSION}",
            CLOSE_UNAUTHORIZED,
        )


async def _handle(
    send: Callable[[BaseModel], Awaitable[None]],
    screen: ScreenSession,
    vision: VisionSession,
    msg: ClientMessage,
) -> None:
    if isinstance(msg, Ping):
        await send(Pong(payload=PongPayload(ping_id=msg.id)))
    elif isinstance(msg, TaskCancel):
        # Only vision questions are cancellable until the Phase 5 task engine exists.
        if not await vision.cancel(msg.payload.task_id):
            await send(_error("unknown_task", f"No task {msg.payload.task_id!r}", msg.id))
    elif isinstance(msg, Hello):
        await send(_error("already_authenticated", "Session already authenticated", msg.id))
    elif isinstance(msg, PermissionSet):
        await screen.set_permission(msg.payload.screen_capture)
    elif isinstance(msg, MonitorsList):
        await screen.send_monitors()
    elif isinstance(msg, ScreenCapture):
        await screen.capture_once(msg.payload, msg.id)
    elif isinstance(msg, ScreenStreamStart):
        if screen.allowed:
            screen.start_stream(msg.payload)
        else:
            await send(_error("permission_denied", "Screen capture is not allowed", msg.id))
    elif isinstance(msg, ScreenStreamStop):
        screen.stop_stream()
    elif isinstance(msg, ModelsList):
        vision.spawn(vision.send_models())
    elif isinstance(msg, ModelSelect):
        vision.spawn(vision.select(msg.payload.name, msg.id))
    elif isinstance(msg, VisionAsk):
        await vision.ask(msg)


@router.websocket("/ws")
async def ws_endpoint(ws: WebSocket) -> None:
    settings: Settings = ws.app.state.settings
    origin = ws.headers.get("origin")
    if origin is not None and not _ALLOWED_ORIGIN.match(origin):
        log.warning("Rejected WebSocket from origin %r", origin)
        await ws.close(code=CLOSE_FORBIDDEN_ORIGIN)
        return

    await ws.accept()
    try:
        await _handshake(ws, settings)
    except _HandshakeFailed as e:
        log.warning("WebSocket handshake failed: %s", e.code)
        await _send(ws, _error(e.code, e.message))
        await ws.close(code=e.close_code)
        return
    except WebSocketDisconnect:
        return

    session_id = uuid4().hex
    log.info("WebSocket session %s connected (origin %r)", session_id, origin)
    await _send(
        ws,
        Welcome(
            payload=WelcomePayload(
                server_version=__version__,
                protocol_version=PROTOCOL_VERSION,
                session_id=session_id,
            )
        ),
    )
    lock = asyncio.Lock()  # streams send from a background task; never interleave frames

    async def send(msg: BaseModel) -> None:
        async with lock:
            await _send(ws, msg)

    screen = ScreenSession(send, ws.app.state)
    vision = VisionSession(send, ws.app.state, screen)
    await screen.send_permission_state()
    try:
        while True:
            try:
                msg = await _receive(ws)
            except ValidationError as e:
                # Report only the error count; message content may be private.
                await send(_error("invalid_message", f"{e.error_count()} validation errors"))
                continue
            await _handle(send, screen, vision, msg)
    except WebSocketDisconnect as e:
        log.info("WebSocket session %s disconnected (code %s)", session_id, e.code)
    finally:
        screen.stop_stream()
        vision.close()
