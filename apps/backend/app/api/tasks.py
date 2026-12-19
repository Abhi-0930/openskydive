"""Agent tasks for one WebSocket session: start, confirmations, cancel."""

import asyncio
import logging
from typing import Any
from uuid import uuid4

from app.agent.loop import Agent, Task
from app.agent.models import AgentStep, TaskOutcome
from app.agent.targets import DesktopTarget, PhoneTarget, Target
from app.android.adb import AdbError
from app.api.permissions import CLOUD_CONSENT, cloud_blocked
from app.api.phone import ready_phone
from app.api.screen import ScreenSession, Send
from app.schemas.messages import (
    ErrorCode,
    ErrorPayload,
    ServerError,
    TaskConfirm,
    TaskConfirmPayload,
    TaskConfirmReply,
    TaskProgress,
    TaskProgressPayload,
    TaskStart,
    TaskStep,
    TaskStepPayload,
    TaskThinking,
    TaskThinkingPayload,
)

log = logging.getLogger(__name__)
CONFIRM_TIMEOUT_S = 120


class TaskSession:
    def __init__(self, send: Send, app_state: Any, screen: ScreenSession) -> None:
        self._send = send
        self._state = app_state
        self._screen = screen
        self._task: asyncio.Task[None] | None = None
        self._task_id: str | None = None
        self._pending: dict[str, asyncio.Future[bool]] = {}

    def _missing_permission(self, device: str = "desktop") -> str | None:
        if cloud_blocked(self._state):  # also stops a running task if consent is withdrawn
            return CLOUD_CONSENT
        if device != "desktop":
            return None if self._state.phone_allowed else "Phone control is not allowed"
        if not self._screen.allowed:
            return "Screen capture is not allowed"
        if not self._state.automation_allowed:
            return "Computer control is not allowed"
        return None

    async def start(self, msg: TaskStart) -> None:
        if self._task and not self._task.done():
            await self._error("busy", "A task is already running", msg.id)
        elif reason := self._missing_permission(msg.payload.device):
            await self._error("permission_denied", reason, msg.id)
        elif not self._state.vision_model:
            await self._error("model_unsupported", "Select a vision model first", msg.id)
        elif self._state.automation_lock.locked():
            await self._error("busy", "Other actions are still running", msg.id)
        else:
            self._task_id = msg.id
            self._task = asyncio.create_task(self._run(msg))

    async def _target(self, device: str, instruction: str) -> Target:
        if device == "desktop":
            width = self._state.settings.agent_image_width
            # Only the ModelRouter has it: a provider's own cap, e.g. Groq's smaller screenshots.
            cap = getattr(self._state.models, "image_width_for", None)
            if cap and (limit := cap(self._state.vision_model)):
                width = min(width, limit)
            return DesktopTarget(self._state.executor, width)
        name, executor = await ready_phone(self._state, device)
        return PhoneTarget(executor, name, instruction)

    async def _run(self, msg: TaskStart) -> None:
        task = Task(msg.id, msg.payload.instruction, msg.payload.max_steps)
        device = msg.payload.device
        try:
            target = await self._target(device, msg.payload.instruction)
        except AdbError as e:
            await self._progress(task.id, "failed", str(e))
            return
        agent = Agent(
            self._state.models,
            self._state.vision_model,
            target,
            confirm=lambda actions, reason, window: self._confirm(task.id, actions, reason, window),
            emit_step=lambda step: self._step(task.id, step),
            emit_progress=lambda text: self._progress(task.id, "running", text),
            permitted=lambda: self._missing_permission(device),
            confirm_mode=self._state.settings.agent_confirm,
            emit_thinking=lambda chars: self._thinking(task.id, chars),
        )
        log.info("Task %s started on %s (max %d steps)", task.id, device, task.max_steps)
        outcome: TaskOutcome
        async with self._state.automation_lock:
            try:
                outcome, message = await agent.run(task)
            except asyncio.CancelledError:
                log.info("Task %s cancelled after %d steps", task.id, len(task.steps))
                await self._progress(task.id, "cancelled", "Cancelled.")
                raise
            except Exception:
                log.exception("Task %s crashed", task.id)
                outcome, message = "failed", "Internal error; see the backend log."
        log.info("Task %s %s after %d steps", task.id, outcome, len(task.steps))
        await self._progress(task.id, outcome, message)

    async def _confirm(
        self, task_id: str, actions: list[Any], reason: str, window: str | None
    ) -> bool:
        request_id = uuid4().hex
        fut: asyncio.Future[bool] = asyncio.get_running_loop().create_future()
        self._pending[request_id] = fut
        payload = TaskConfirmPayload(
            task_id=task_id,
            request_id=request_id,
            actions=[a.model_dump() for a in actions],
            reason=reason,
            window=window,
        )
        await self._send(TaskConfirm(payload=payload))
        try:
            return await asyncio.wait_for(fut, CONFIRM_TIMEOUT_S)
        except TimeoutError:
            return False  # no answer is a no
        finally:
            self._pending.pop(request_id, None)

    async def reply(self, msg: TaskConfirmReply) -> None:
        fut = self._pending.get(msg.payload.request_id)
        if fut is None or fut.done():
            await self._error("unknown_task", "No pending confirmation with that id", msg.id)
        else:
            fut.set_result(msg.payload.approved)

    def cancel(self, task_id: str) -> bool:
        if task_id != self._task_id or not self._task or self._task.done():
            return False
        self._task.cancel()  # its handler reports "cancelled"
        return True

    def close(self) -> None:
        if self._task:
            self._task.cancel()

    async def _thinking(self, task_id: str, chars: int) -> None:
        await self._send(TaskThinking(payload=TaskThinkingPayload(task_id=task_id, chars=chars)))

    async def _step(self, task_id: str, step: AgentStep) -> None:
        await self._send(TaskStep(payload=TaskStepPayload(task_id=task_id, step=step)))

    async def _progress(self, task_id: str, status: Any, message: str) -> None:
        payload = TaskProgressPayload(task_id=task_id, status=status, message=message)
        await self._send(TaskProgress(payload=payload))

    async def _error(self, code: ErrorCode, message: str, reply_to: str) -> None:
        await self._send(
            ServerError(payload=ErrorPayload(code=code, message=message, reply_to=reply_to))
        )
