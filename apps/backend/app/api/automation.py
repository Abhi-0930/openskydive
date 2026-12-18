"""Action batches and emergency stop, over WebSocket and an authenticated HTTP endpoint."""

import asyncio
import hmac
import logging
from typing import Any

from fastapi import APIRouter, Header, HTTPException, Request

from app.api import permissions
from app.api.screen import ScreenSession, Send
from app.automation.actions import ActionStatus, CaptureScreen
from app.automation.executor import Executor
from app.schemas.messages import (
    ActionDone,
    ActionDonePayload,
    ActionResult,
    ActionResultPayload,
    ActionRun,
    ErrorCode,
    ErrorPayload,
    ServerError,
)

log = logging.getLogger(__name__)
router = APIRouter()


async def set_allowed(state: Any, allowed: bool, what: str = "automation") -> None:
    """Grant or revoke computer control ("automation") or phone control ("phone")."""
    setattr(state, f"{what}_allowed", allowed)
    executor: Executor = state.executor
    if allowed:
        executor.stop_event.clear()  # re-enabling clears an earlier emergency stop
    elif what == "automation":
        executor.stop_event.set()  # stops desktop and phone (revoking phone stops only the phone)
    log.info("%s permission %s", what.capitalize(), "granted" if allowed else "revoked")


async def emergency_stop(state: Any) -> None:
    log.warning("Emergency stop")
    await set_allowed(state, False)
    state.phone_allowed = False  # stops the phone too
    await permissions.broadcast(state)


@router.post("/automation/stop", status_code=204)
async def stop_endpoint(request: Request, authorization: str = Header(default="")) -> None:
    """For the desktop app's global shortcut, which has no WebSocket of its own."""
    token = request.app.state.settings.auth_token.get_secret_value()
    if not hmac.compare_digest(authorization.encode(), f"Bearer {token}".encode()):
        raise HTTPException(status_code=401)
    await emergency_stop(request.app.state)


class AutomationSession:
    def __init__(self, send: Send, app_state: Any, screen: ScreenSession) -> None:
        self._send = send
        self._state = app_state
        self._screen = screen
        self._task: asyncio.Task[None] | None = None

    async def run_batch(self, msg: ActionRun) -> None:
        lock: asyncio.Lock = self._state.automation_lock
        if not self._state.automation_allowed:
            await self._error("permission_denied", "Computer control is not allowed", msg.id)
        elif lock.locked():
            await self._error("busy", "Other actions are still running", msg.id)
        elif not self._screen.allowed and any(
            isinstance(a, CaptureScreen) for a in msg.payload.actions
        ):
            await self._error("permission_denied", "Screen capture is not allowed", msg.id)
        else:
            self._task = asyncio.create_task(self._run(msg))

    async def _run(self, msg: ActionRun) -> None:
        executor: Executor = self._state.executor
        status: ActionStatus = "succeeded"
        async with self._state.automation_lock:
            for i, action in enumerate(msg.payload.actions):
                record = await executor.run(action, f"{msg.id}:{i}")
                await self._send(
                    ActionResult(payload=ActionResultPayload(batch_id=msg.id, record=record))
                )
                if record.status != "succeeded":
                    status = record.status
                    break
        await self._send(ActionDone(payload=ActionDonePayload(batch_id=msg.id, status=status)))

    def close(self) -> None:
        if self._task:
            self._task.cancel()  # the action already on the automation thread still finishes

    async def _error(self, code: ErrorCode, message: str, reply_to: str) -> None:
        await self._send(
            ServerError(payload=ErrorPayload(code=code, message=message, reply_to=reply_to))
        )
