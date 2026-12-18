"""Screen-capture messages for one WebSocket session, behind the app-wide permission flag."""

import asyncio
import base64
import logging
from collections.abc import Awaitable, Callable
from typing import Any

from pydantic import BaseModel

from app.perception.capture import capture, list_monitors
from app.perception.windows import get_active_window
from app.schemas.messages import (
    CaptureOptions,
    ErrorCode,
    ErrorPayload,
    Monitors,
    MonitorsPayload,
    PermissionState,
    PermissionStatePayload,
    ScreenFrame,
    ScreenFramePayload,
    ServerError,
    StreamOptions,
)

log = logging.getLogger(__name__)
Send = Callable[[BaseModel], Awaitable[None]]


class ScreenSession:
    def __init__(self, send: Send, app_state: Any) -> None:
        self._send = send
        # App-wide, in memory: survives reconnects, resets when the backend restarts.
        self._state = app_state
        self._stream: asyncio.Task[None] | None = None

    @property
    def allowed(self) -> bool:
        return bool(self._state.screen_capture_allowed)

    async def send_permission_state(self) -> None:
        await self._send(
            PermissionState(payload=PermissionStatePayload(screen_capture=self.allowed))
        )

    async def set_permission(self, allowed: bool) -> None:
        self._state.screen_capture_allowed = allowed
        log.info("Screen capture permission %s", "granted" if allowed else "revoked")
        if not allowed:
            self.stop_stream()
        await self.send_permission_state()

    async def send_monitors(self) -> None:
        monitors = await asyncio.to_thread(list_monitors)
        await self._send(Monitors(payload=MonitorsPayload(monitors=monitors)))

    async def capture_once(self, opts: CaptureOptions, reply_to: str | None) -> bool:
        """Capture and send one frame; on failure send an error. Returns success."""
        if not self.allowed:
            await self._error("permission_denied", "Screen capture is not allowed", reply_to)
            return False
        try:
            frame, window = await asyncio.to_thread(_grab, opts)
        except IndexError as e:
            await self._error("invalid_monitor", str(e), reply_to)
            return False
        except Exception:
            log.exception("Screen capture failed")
            await self._error("capture_failed", "Screen capture failed", reply_to)
            return False
        payload = ScreenFramePayload(
            monitor=frame.monitor,
            width=frame.width,
            height=frame.height,
            data=base64.b64encode(frame.jpeg).decode("ascii"),
            captured_at=frame.captured_at_ms,
            active_window=window,
            reply_to=reply_to,
        )
        await self._send(ScreenFrame(payload=payload))
        return True

    def start_stream(self, opts: StreamOptions) -> None:
        self.stop_stream()
        self._stream = asyncio.create_task(self._run_stream(opts))

    def stop_stream(self) -> None:
        if self._stream:
            self._stream.cancel()
            self._stream = None

    async def _run_stream(self, opts: StreamOptions) -> None:
        # Sleep after each awaited send: a slow client slows the stream instead of queueing frames.
        while True:
            if not await self.capture_once(opts, None):
                return
            await asyncio.sleep(opts.interval_ms / 1000)

    async def _error(self, code: ErrorCode, message: str, reply_to: str | None) -> None:
        await self._send(
            ServerError(payload=ErrorPayload(code=code, message=message, reply_to=reply_to))
        )


def _grab(opts: CaptureOptions) -> tuple[Any, Any]:
    return capture(opts.monitor, opts.max_width, opts.quality), get_active_window()
