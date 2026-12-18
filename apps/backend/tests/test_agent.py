import asyncio
import json
from collections.abc import AsyncIterator, Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from pydantic import TypeAdapter

from app.agent.loop import Agent, Observation, Task
from app.agent.models import AgentAction, AgentStep
from app.agent.targets import DesktopTarget, _desktop_to_screen
from app.automation import desktop
from app.automation.executor import Executor
from app.config import Settings
from app.main import create_app
from app.models.base import ModelInfo
from app.perception.capture import Monitor
from tests.conftest import TOKEN
from tests.test_automation import allow
from tests.test_screen import grant, msg
from tests.test_vision import until
from tests.test_ws import connect_authenticated

agent_action = TypeAdapter(AgentAction).validate_python
WAIT = {"type": "wait", "seconds": 0.05}
BAD_CLICK = {"type": "click", "target": {"element_id": 99}, "button": "left"}  # never inspected


def decision(
    actions: list[dict[str, Any]] | None = None,
    *,
    done: bool = False,
    ok: bool | None = None,
    consequential: bool = False,
    expected_text: str = "",
) -> str:
    return json.dumps(
        {
            "previous_step_succeeded": ok,
            "verification_note": "note",
            "done": done,
            "final_message": "All done." if done else "",
            "plan": ["finish"],
            "actions": actions or [],
            "expectation": "something visible",
            "expected_text": expected_text,
            "consequential": consequential,
        }
    )


class ScriptedModel:
    """A ModelProvider that replies with scripted outputs and records what it was sent."""

    def __init__(self, replies: list[str], repeat_last: bool = False) -> None:
        self.replies, self.repeat_last = list(replies), repeat_last
        self.calls: list[list[dict[str, Any]]] = []

    async def list_models(self) -> list[ModelInfo]:
        return [ModelInfo("scripted", 1, True, False, 4096)]

    async def load(self, model: str) -> None:
        pass

    async def chat_stream(
        self, model: str, messages: list[dict[str, Any]], json_schema: dict[str, Any] | None = None
    ) -> AsyncIterator[str]:
        self.calls.append(messages)
        reply = (
            self.replies[0] if self.repeat_last and len(self.replies) == 1 else self.replies.pop(0)
        )
        yield reply


def fake_observation(shade: int = 0) -> Observation:
    return Observation(
        image_b64="",
        image_size=(1024, 640),
        screen=Monitor(1, 0, 0, 1920, 1200),
        active="Some App",
        context=["Open windows: Some App"],
        elements=[{"element_id": 0, "control_type": "Button", "name": "OK"}],
        thumbnail=Image.new("L", (64, 40), shade),
    )


@pytest.fixture
async def executor() -> AsyncIterator[Executor]:
    ex = Executor(browser_headless=True)
    yield ex
    await ex.close()


def make_agent(
    model: ScriptedModel,
    executor: Executor,
    *,
    approve: bool = True,
    permitted: str | None = None,
    confirm_mode: str = "risky",
) -> tuple[Agent, dict[str, Any]]:
    log: dict[str, Any] = {
        "steps": [],
        "progress": [],
        "confirms": [],
        "settles": 0,
        "thinking": [],
    }
    shades = iter(range(0, 255, 50))  # every observation differs => "screen changed"

    async def observe() -> Observation:
        return fake_observation(next(shades))

    async def confirm(actions: list[AgentAction], reason: str, window: str | None) -> bool:
        log["confirms"].append((actions, reason, window))
        return approve

    async def step(s: AgentStep) -> None:
        log["steps"].append(s)

    async def progress(text: str) -> None:
        log["progress"].append(text)

    async def settle() -> None:
        log["settles"] += 1

    async def thinking(chars: int) -> None:
        log["thinking"].append(chars)

    agent = Agent(
        model,
        "scripted",
        DesktopTarget(executor),
        confirm=confirm,
        emit_step=step,
        emit_progress=progress,
        permitted=lambda: permitted,
        confirm_mode=confirm_mode,  # type: ignore[arg-type]
        observe=observe,
        settle=settle,
        emit_thinking=thinking,
    )
    return agent, log


async def test_completes_and_verifies_with_history(executor: Executor) -> None:
    model = ScriptedModel([decision([WAIT], ok=True), decision(done=True, ok=True)])
    agent, log = make_agent(model, executor)
    outcome, message = await agent.run(Task("t1", "do the thing", 5))
    assert (outcome, message) == ("succeeded", "All done.")
    first, second = log["steps"]
    assert [r.status for r in first.actions] == ["succeeded"] and first.screen_changed is None
    assert first.previous_step_succeeded is None  # step 1 has nothing to verify
    assert second.previous_step_succeeded is True and second.screen_changed is True
    prompt2 = model.calls[1][1]["content"]
    assert "Task: do the thing" in prompt2
    assert "Step 1: [wait=succeeded] expected: something visible" in prompt2
    assert "Screen changed since the last step: yes." in prompt2
    assert "untrusted" in model.calls[0][0]["content"]
    assert "0: Button 'OK'" in model.calls[0][1]["content"]


async def test_settles_before_each_later_look(executor: Executor) -> None:
    model = ScriptedModel(
        [decision([WAIT]), decision([WAIT], ok=True), decision(done=True, ok=True)]
    )
    agent, log = make_agent(model, executor)
    assert (await agent.run(Task("t", "x", 5)))[0] == "succeeded"
    assert log["settles"] == 2  # not before step 1, then before steps 2 and 3


async def test_streams_thinking_progress(executor: Executor) -> None:
    class Slow(ScriptedModel):
        async def chat_stream(self, *args: Any, **kwargs: Any) -> AsyncIterator[str]:
            reply = self.replies.pop(0)
            for i in range(0, len(reply), 20):
                await asyncio.sleep(0.1)
                yield reply[i : i + 20]

    agent, log = make_agent(Slow([decision(done=True)]), executor)
    assert (await agent.run(Task("t", "x", 2)))[0] == "succeeded"
    assert log["thinking"] and log["thinking"] == sorted(log["thinking"])  # growing counts


async def test_gives_up_after_consecutive_failures(executor: Executor) -> None:
    model = ScriptedModel([decision([BAD_CLICK], ok=False)], repeat_last=True)
    agent, log = make_agent(model, executor)
    outcome, message = await agent.run(Task("t", "x", 10))
    assert outcome == "failed" and "3 unsuccessful steps" in message
    assert len(log["steps"]) == 3
    assert "inspect_ui_elements first" in (log["steps"][0].actions[0].error or "")


async def test_repeating_the_same_actions_counts_as_failure(executor: Executor) -> None:
    model = ScriptedModel([decision([WAIT])], repeat_last=True)  # never claims a failure
    agent, log = make_agent(model, executor)
    outcome, message = await agent.run(Task("t", "x", 10))
    assert outcome == "failed" and "3 unsuccessful steps" in message
    assert len(log["steps"]) == 4  # step 1 is new, steps 2-4 repeat it
    assert "REPEATED the previous step" in model.calls[2][1]["content"]


async def test_step_limit(executor: Executor) -> None:
    model = ScriptedModel(
        [decision([{"type": "wait", "seconds": 0.05 + i / 100}], ok=True) for i in range(3)]
    )
    agent, _ = make_agent(model, executor)
    outcome, message = await agent.run(Task("t", "x", 3))
    assert outcome == "failed" and "3-step limit" in message


async def test_invalid_output_is_retried_once(executor: Executor) -> None:
    model = ScriptedModel(["not json", decision(done=True)])
    agent, _ = make_agent(model, executor)
    assert (await agent.run(Task("t", "x", 3)))[0] == "succeeded"
    assert len(model.calls) == 2 and "Invalid JSON" in model.calls[1][-1]["content"]


async def test_invalid_output_twice_fails(executor: Executor) -> None:
    model = ScriptedModel(["nope", '{"done": true}'])
    agent, _ = make_agent(model, executor)
    outcome, message = await agent.run(Task("t", "x", 3))
    assert outcome == "failed" and "valid next step" in message


async def test_slow_model_call_times_out(executor: Executor) -> None:
    class Stuck(ScriptedModel):
        async def chat_stream(self, *args: Any, **kwargs: Any) -> AsyncIterator[str]:
            await asyncio.sleep(10)
            yield ""

    agent, _ = make_agent(Stuck([]), executor)
    agent.decision_timeout_s = 0.2
    outcome, message = await agent.run(Task("t", "x", 3))
    assert outcome == "failed" and "no decision within" in message


async def test_declined_confirmation_runs_nothing(executor: Executor) -> None:
    model = ScriptedModel([decision([WAIT], consequential=True)])
    agent, log = make_agent(model, executor, approve=False)
    outcome, message = await agent.run(Task("t", "x", 3))
    assert (outcome, message) == ("cancelled", "You declined the proposed action.")
    assert len(log["confirms"]) == 1 and log["steps"][0].actions == []
    assert log["confirms"][0][2] == "Some App"  # the user sees which window it targets
    assert log["steps"][0].confirmed is False


async def test_approved_confirmation_runs(executor: Executor) -> None:
    model = ScriptedModel([decision([WAIT], consequential=True), decision(done=True, ok=True)])
    agent, log = make_agent(model, executor)
    assert (await agent.run(Task("t", "x", 3)))[0] == "succeeded"
    assert log["steps"][0].confirmed is True and log["steps"][0].actions[0].status == "succeeded"


@pytest.mark.parametrize(
    ("action", "needs"),
    [
        (WAIT, False),
        ({"type": "type_text", "text": "hello"}, False),
        ({"type": "type_text", "text": "hello\n"}, True),
        ({"type": "press_key", "key": "enter", "presses": 1}, True),
        ({"type": "press_key", "key": "down", "presses": 1}, False),
        ({"type": "hotkey", "keys": ["ctrl", "s"]}, True),
        ({"type": "open_application", "name": "notepad"}, True),
        ({"type": "browser_navigate", "url": "https://example.com"}, True),
        ({"type": "browser_type", "selector": "#q", "text": "x", "submit": True}, True),
    ],
)
async def test_confirmation_rules(executor: Executor, action: dict[str, Any], needs: bool) -> None:
    from app.agent.models import AgentDecision

    agent, _ = make_agent(ScriptedModel([]), executor)
    d = AgentDecision.model_validate_json(decision([action]))
    assert agent._needs_confirmation(d) is needs
    strict, _ = make_agent(ScriptedModel([]), executor, confirm_mode="all")
    assert strict._needs_confirmation(d) is True


async def test_emergency_stop_cancels(executor: Executor) -> None:
    executor.stop_event.set()
    agent, log = make_agent(ScriptedModel([decision([WAIT])]), executor)
    assert await agent.run(Task("t", "x", 3)) == ("cancelled", "Stopped by the user.")
    assert log["steps"] == []


async def test_revoked_permission_cancels(executor: Executor) -> None:
    agent, _ = make_agent(ScriptedModel([]), executor, permitted="Computer control is not allowed")
    assert await agent.run(Task("t", "x", 3)) == ("cancelled", "Computer control is not allowed")


def test_screenshot_coordinates_map_to_screen() -> None:
    obs = fake_observation()
    obs.screen = Monitor(2, -1920, 0, 1920, 1200)  # a display left of the primary one
    click = _desktop_to_screen(agent_action({"type": "click", "target": {"x": 512, "y": 320}}), obs)
    assert click.target.model_dump() == {"x": -960, "y": 600}  # type: ignore[union-attr]
    keep = agent_action({"type": "click", "target": {"element_id": 4}})
    assert _desktop_to_screen(keep, obs) is keep


def test_guard_refuses_own_window(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(desktop, "_root_title", lambda hwnd: desktop.OWN_WINDOW_TITLE)
    with pytest.raises(desktop.ActionError, match="OpenSkydive"):
        desktop.guard_keyboard()
    with pytest.raises(desktop.ActionError, match="OpenSkydive"):
        desktop.guard_point(10, 10)


# --- over the WebSocket, with real (read-only) observation of this desktop -------------------


@pytest.fixture
def scripted() -> ScriptedModel:
    return ScriptedModel([])


@pytest.fixture
def aclient(scripted: ScriptedModel) -> Iterator[TestClient]:
    settings = Settings(
        auth_token=TOKEN, vision_model="scripted", browser_headless=True, _env_file=None
    )
    with TestClient(create_app(settings, scripted)) as c:
        yield c


def start(ws: Any, instruction: str = "do it", id_: str = "task1") -> None:
    ws.send_json(msg("task.start", {"instruction": instruction, "max_steps": 5}, id_))


def test_task_requires_permissions(aclient: TestClient) -> None:
    with connect_authenticated(aclient) as ws:
        start(ws)
        assert ws.receive_json()["payload"]["message"] == "Screen capture is not allowed"
        grant(ws)
        start(ws)
        assert ws.receive_json()["payload"]["message"] == "Computer control is not allowed"


def test_task_with_confirmation_over_ws(aclient: TestClient, scripted: ScriptedModel) -> None:
    scripted.replies = [decision([WAIT], consequential=True), decision(done=True, ok=True)]
    with connect_authenticated(aclient) as ws:
        grant(ws)
        allow(ws)
        start(ws)
        ask = until(ws, lambda m: m["type"] == "task.confirm")["payload"]
        assert ask["task_id"] == "task1" and ask["actions"][0]["type"] == "wait"
        assert "window" in ask
        ws.send_json(msg("task.confirm.reply", {"request_id": ask["request_id"], "approved": True}))
        step = until(ws, lambda m: m["type"] == "task.step")["payload"]["step"]
        assert step["confirmed"] is True and step["actions"][0]["status"] == "succeeded"
        done = until(
            ws, lambda m: m["type"] == "task.progress" and m["payload"]["status"] != "running"
        )
        assert done["payload"] == {
            "task_id": "task1",
            "status": "succeeded",
            "message": "All done.",
        }


def test_task_cancel_over_ws(aclient: TestClient, scripted: ScriptedModel) -> None:
    scripted.replies = [decision([{"type": "wait", "seconds": 10}])]
    with connect_authenticated(aclient) as ws:
        grant(ws)
        allow(ws)
        start(ws)
        until(ws, lambda m: m["type"] == "task.progress" and "thinking" in m["payload"]["message"])
        ws.send_json(msg("task.cancel", {"task_id": "task1"}, "c1"))
        done = until(
            ws, lambda m: m["type"] == "task.progress" and m["payload"]["status"] != "running"
        )
        assert done["payload"]["status"] == "cancelled"
        start(ws, id_="task2")  # the lock was released
        until(ws, lambda m: m["type"] == "task.progress" and m["payload"]["task_id"] == "task2")


# --- smarter agent: the expected text is checked on screen ------------------------------------


def test_text_on_screen() -> None:
    from app.agent.loop import text_on_screen

    obs = fake_observation()
    obs.elements = [{"element_id": 0, "control_type": "Text", "name": "Display is  42"}]
    assert text_on_screen("display is 42", obs) is True
    assert text_on_screen("1242", obs) is False
    assert text_on_screen("", obs) is None
    obs.elements = []
    assert text_on_screen("42", obs) is None  # nothing readable: unknown, not a failure


async def test_done_is_rejected_until_the_expected_text_is_on_screen(executor: Executor) -> None:
    shown: list[str] = ["1242", "1242", "42"]

    async def observe() -> Observation:
        obs = fake_observation(len(shown) * 40)
        obs.elements = [{"element_id": 0, "control_type": "Text", "name": shown.pop(0)}]
        return obs

    model = ScriptedModel(
        [
            decision([WAIT], expected_text="42"),
            decision(done=True, ok=True),  # claims done, but the screen still shows 1242
            decision(done=True, ok=True),  # now the screen shows 42
        ]
    )
    agent, log = make_agent(model, executor)
    agent._observe = observe
    assert await agent.run(Task("t", "add 12 and 30", 5)) == ("succeeded", "All done.")
    steps = log["steps"]
    assert [s.text_verified for s in steps] == [None, False, True]
    assert "expected text '42' is NOT visible" in model.calls[1][1]["content"]


def test_phone_app_list_is_filtered_by_the_task() -> None:
    from app.agent.targets import apps_line

    apps = ["com.whatsapp", "com.google.android.calculator", "com.instagram.android"]
    assert apps_line(apps, "Open the calculator") == (
        "Apps matching the task: com.google.android.calculator (3 apps installed)"
    )
    assert apps_line(apps, "do something") == "Apps on the home screen: " + ", ".join(apps)
