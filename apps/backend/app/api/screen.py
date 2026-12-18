"""Screen-capture messages for one WebSocket session, behind the app-wide permission flag."""

import asyncio
import base64
import logging
import time
from collections.abc import Awaitable, Callable
from typing import Any

from pydantic import BaseModel

from app.perception.capture import capture, list_monitors
from app.perception.watch import CHANGE_THRESHOLD, difference, grab_thumbnail
from app.perception.windows import get_active_window
from app.schemas.messages import (
    CaptureOptions,
    ErrorCode,
    ErrorPayload,
    Monitors,
    MonitorsPayload,
    ScreenChanged,
    ScreenChangedPayload,
    ScreenFrame,
    ScreenFramePayload,
    ScreenWatchStartPayload,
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
        self.app_state = app_state
        self._stream: asyncio.Task[None] | None = None
        self._watch: asyncio.Task[None] | None = None

    @property
    def allowed(self) -> bool:
        return bool(self._state.screen_capture_allowed)

    async def set_permission(self, allowed: bool) -> None:
        self._state.screen_capture_allowed = allowed
        log.info("Screen capture permission %s", "granted" if allowed else "revoked")
        if not allowed:
            self.stop_stream()
            self.stop_watch()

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

    async def start_watch(self, opts: ScreenWatchStartPayload, reply_to: str) -> None:
        if not self.allowed:
            await self._error("permission_denied", "Screen capture is not allowed", reply_to)
            return
        self.stop_watch()
        self._watch = asyncio.create_task(self._run_watch(opts))

    def stop_watch(self) -> None:
        if self._watch:
            self._watch.cancel()
            self._watch = None

    async def _run_watch(self, opts: ScreenWatchStartPayload) -> None:
        """Report only real changes (pixels or active window); the first look is a baseline."""
        last_thumb, last_title = None, object()
        while self.allowed:
            thumb = await asyncio.to_thread(grab_thumbnail, opts.monitor)
            window = await asyncio.to_thread(get_active_window)
            title = window.title if window else None
            diff = 255.0 if last_thumb is None else difference(last_thumb, thumb)
            if diff > CHANGE_THRESHOLD or title != last_title:
                payload = ScreenChangedPayload(
                    active_window=title,
                    window_changed=title != last_title,
                    change=round(diff, 1),
                    captured_at=int(time.time() * 1000),
                )
                await self._send(ScreenChanged(payload=payload))
                last_thumb, last_title = thumb, title
            await asyncio.sleep(opts.interval_ms / 1000)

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
