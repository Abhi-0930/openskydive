"""The agent loop: observe -> decide (and verify the last step) -> confirm -> act -> repeat.

Verification is folded into the next decision: the model sees the new screen plus what the previous
step expected, and must judge it. Deterministic signals back it up: an action that failed, and
whether the screen changed at all. Everything is bounded: steps, consecutive failures, bad output.

What is operated (this desktop or a phone) is a Target (targets.py); the loop is the same.
"""

import asyncio
import logging
import re
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any, Literal

from pydantic import ValidationError

from app.agent.models import AgentDecision, AgentStep, TaskOutcome
from app.agent.targets import Observation, PhoneUnavailable, Target
from app.android.adb import AdbError
from app.models.base import ModelError, ModelProvider
from app.perception.watch import changed as screen_changed

log = logging.getLogger(__name__)

MAX_CONSECUTIVE_FAILURES = 3
DECISION_TIMEOUT_S = 300.0  # per model call; CPU decisions normally take 60-100 s
ConfirmMode = Literal["risky", "all"]

__all__ = ["Agent", "Observation", "Task"]


@dataclass
class Task:
    id: str
    instruction: str
    max_steps: int
    steps: list[AgentStep] = field(default_factory=list)
    repeats: set[int] = field(default_factory=set)  # steps that repeated the previous actions


class Agent:
    def __init__(
        self,
        provider: ModelProvider,
        model: str,
        target: Target,
        *,
        confirm: Callable[[list[Any], str, str | None], Awaitable[bool]],
        emit_step: Callable[[AgentStep], Awaitable[None]],
        emit_progress: Callable[[str], Awaitable[None]],
        permitted: Callable[[], str | None],
        confirm_mode: ConfirmMode = "risky",
        observe: Callable[[], Awaitable[Observation]] | None = None,
        settle: Callable[[], Awaitable[object]] | None = None,
        emit_thinking: Callable[[int], Awaitable[None]] | None = None,
    ) -> None:
        self._provider, self._model, self._target = provider, model, target
        self._confirm, self._emit_step, self._progress = confirm, emit_step, emit_progress
        self._permitted, self._confirm_mode = permitted, confirm_mode
        self._observe = observe or target.observe
        self._settle = settle or target.settle
        self._thinking = emit_thinking
        self._schema = target.decision_model.model_json_schema(mode="serialization")
        self.decision_timeout_s = DECISION_TIMEOUT_S

    async def run(self, task: Task) -> tuple[TaskOutcome, str]:
        try:
            return await self._run(task)
        except PhoneUnavailable as e:  # locked, screen off: the user must act, not the agent
            return "cancelled", str(e)
        except AdbError as e:
            return "failed", f"Lost the phone: {e}"

    async def _run(self, task: Task) -> tuple[TaskOutcome, str]:
        failures = 0
        previous: Observation | None = None
        last_actions: list[Any] | None = None  # to catch a model proposing the same thing again
        expected = ""  # text the last step said would appear; checked on the next look
        for index in range(1, task.max_steps + 1):
            if reason := self._stopped():
                return "cancelled", reason
            await self._progress(f"Step {index}: looking at the screen")
            if previous is not None:
                # Look once the UI has finished reacting, not mid-animation or mid-launch.
                await self._settle()
            obs = await self._observe()
            changed = (
                None if previous is None else screen_changed(previous.thumbnail, obs.thumbnail)
            )
            text_check = text_on_screen(expected, obs)
            await self._progress(f"Step {index}: thinking")
            t0 = time.monotonic()
            try:
                decision = await self._decide(task, index, obs, changed, expected, text_check)
            except (ModelError, ValidationError) as e:
                return "failed", f"The model could not produce a valid next step: {e}"[:300]
            model_ms = round((time.monotonic() - t0) * 1000)
            if index == 1:  # nothing to verify yet, whatever a small model claims
                decision.previous_step_succeeded = None

            if decision.done and text_check is not False:
                await self._record(
                    task, index, obs, changed, decision, [], None, model_ms, text_check
                )
                return "succeeded", decision.final_message or "Done."
            if decision.done:
                # The screen contradicts "done": the expected result is not there. Keep going.
                decision.actions = []

            confirmed: bool | None = None
            if decision.actions and self._needs_confirmation(decision):
                await self._progress(f"Step {index}: waiting for your confirmation")
                where = obs.active if self._target.name == "desktop" else self._target.name
                confirmed = await self._confirm(decision.actions, _describe(decision), where)
                if not confirmed:
                    await self._record(
                        task, index, obs, changed, decision, [], False, model_ms, text_check
                    )
                    return "cancelled", "You declined the proposed action."
                await self._target.before_act(obs)

            records = []
            for i, action in enumerate(decision.actions):
                rec = await self._target.run(action, obs, f"{task.id}:{index}:{i}")
                records.append(rec)
                if rec.status != "succeeded":
                    break
            step = await self._record(
                task, index, obs, changed, decision, records, confirmed, model_ms, text_check
            )

            if any(r.status == "stopped" for r in records):
                return "cancelled", "Stopped by the user."
            proposed = [a.model_dump() for a in decision.actions]
            repeated = proposed == last_actions  # a stuck model, whatever it claims
            if repeated:
                task.repeats.add(index)
            step_failed = (
                decision.previous_step_succeeded is False
                or not decision.actions
                or repeated
                or text_check is False
                or any(r.status != "succeeded" for r in step.actions)
            )
            last_actions = proposed
            # Keep checking an unmet expectation until the model names a new one.
            expected = decision.expected_text.strip() or (expected if text_check is False else "")
            failures = failures + 1 if step_failed else 0
            if failures >= MAX_CONSECUTIVE_FAILURES:
                return "failed", f"Gave up after {failures} unsuccessful steps in a row."
            previous = obs
        return "failed", f"Stopped after the {task.max_steps}-step limit without finishing."

    def _stopped(self) -> str | None:
        if self._target.stop_event.is_set():
            return "Stopped by the user."
        return self._permitted()

    def _needs_confirmation(self, d: AgentDecision) -> bool:
        if self._confirm_mode == "all" or d.consequential:
            return True
        return any(self._target.needs_confirmation(a) for a in d.actions)

    async def _decide(
        self,
        task: Task,
        index: int,
        obs: Observation,
        changed: bool | None,
        expected: str = "",
        text_check: bool | None = None,
    ) -> AgentDecision:
        messages: list[dict[str, Any]] = [
            {"role": "system", "content": self._target.system_prompt},
            {
                "role": "user",
                "content": self._prompt(task, index, obs, changed, expected, text_check),
                "images": [obs.image_b64],
            },
        ]
        for attempt in range(2):  # one retry if the output does not validate
            raw = await self._generate(messages)
            try:
                return self._target.decision_model.model_validate_json(raw)
            except ValidationError as e:
                if attempt == 1:
                    raise
                log.warning("Agent output invalid (%d errors); retrying once", e.error_count())
                messages += [
                    {"role": "assistant", "content": raw},
                    {
                        "role": "user",
                        "content": f"Invalid JSON: {e.errors()[0]['msg']}. Reply again.",
                    },
                ]
        raise AssertionError("unreachable")

    async def _generate(self, messages: list[dict[str, Any]]) -> str:
        async def collect() -> str:
            parts: list[str] = []
            chars, last_report = 0, time.monotonic()
            async for text in self._provider.chat_stream(self._model, messages, self._schema):
                parts.append(text)
                chars += len(text)
                if self._thinking and time.monotonic() - last_report > 0.5:  # throttled
                    last_report = time.monotonic()
                    await self._thinking(chars)
            return "".join(parts)

        try:
            return await asyncio.wait_for(collect(), self.decision_timeout_s)
        except TimeoutError:
            raise ModelError(f"no decision within {self.decision_timeout_s:.0f} s") from None

    def _prompt(
        self,
        task: Task,
        index: int,
        obs: Observation,
        changed: bool | None,
        expected: str = "",
        text_check: bool | None = None,
    ) -> str:
        lines = [
            f"Task: {task.instruction}",
            f"Step {index} of at most {task.max_steps}.",
            f"Screenshot size: {obs.image_size[0]}x{obs.image_size[1]} pixels.",
            *self._target.describe(obs),
            *(f"  {e['element_id']}: {e['control_type']} '{e['name']}'" for e in obs.elements),
        ]
        if task.steps:
            lines.append("History:")
            for s in task.steps[-6:]:
                acts = ", ".join(
                    f"{r.type}={r.status}" + (f" ({r.error})" if r.error else "") for r in s.actions
                )
                lines.append(
                    f"  Step {s.index}: [{acts or 'no actions'}] expected: {s.expectation}"
                    + (
                        " (REPEATED the previous step: do something else)"
                        if s.index in task.repeats
                        else ""
                    )
                )
            if changed is not None:
                lines.append(f"Screen changed since the last step: {'yes' if changed else 'no'}.")
            if text_check is not None:
                seen = "IS visible" if text_check else "is NOT visible (so not done yet)"
                lines.append(f"Checked on screen: the expected text '{expected}' {seen}.")
        return "\n".join(lines)

    async def _record(
        self,
        task: Task,
        index: int,
        obs: Observation,
        changed: bool | None,
        d: AgentDecision,
        records: list[Any],
        confirmed: bool | None,
        model_ms: int,
        text_check: bool | None = None,
    ) -> AgentStep:
        step = AgentStep(
            index=index,
            active_window=obs.active,
            screen_changed=changed,
            previous_step_succeeded=d.previous_step_succeeded,
            text_verified=text_check,
            verification_note=d.verification_note,
            plan=d.plan,
            expectation=d.expectation,
            actions=records,
            confirmed=confirmed,
            model_ms=model_ms,
        )
        task.steps.append(step)
        await self._emit_step(step)
        return step


def text_on_screen(text: str, obs: Observation) -> bool | None:
    """Deterministic check of a step's expected text against what the screen exposes.
    None when there is nothing to check (no expectation, or no element list to read)."""
    if not text or not obs.elements:
        return None
    # Whole-word match: "42" must not count as found inside "1242".
    needle = re.compile(r"(?<!\w)" + re.escape(" ".join(text.lower().split())) + r"(?!\w)")
    haystack = [obs.active or ""] + [str(e.get("name") or "") for e in obs.elements]
    return any(needle.search(" ".join(h.lower().split())) for h in haystack)


def _describe(d: AgentDecision) -> str:
    return d.expectation or (d.plan[0] if d.plan else "")
