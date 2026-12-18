import io
import json
import subprocess
import threading
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from pydantic import TypeAdapter, ValidationError

from app.agent.loop import Agent, Task
from app.agent.targets import PhoneTarget
from app.android.actions import PhoneAction
from app.android.adb import Adb, AdbError
from app.android.device import AndroidPhone, parse_elements, quote_for_device_shell
from app.android.executor import PhoneExecutor
from app.config import Settings
from app.main import create_app
from tests.conftest import TOKEN
from tests.test_agent import ScriptedModel, decision
from tests.test_screen import msg
from tests.test_vision import until
from tests.test_ws import connect_authenticated

phone_action = TypeAdapter(PhoneAction).validate_python
SERIAL = "R58N123ABC"

UI_XML = """<?xml version='1.0' encoding='UTF-8' standalone='yes' ?><hierarchy rotation="0">
<node index="0" text="" class="android.widget.FrameLayout" clickable="false"
      bounds="[0,0][1080,2400]">
  <node text="Calculator" content-desc="" resource-id="com.android.launcher:id/icon"
        class="android.widget.TextView" clickable="true" focusable="true" focused="false"
        password="false" bounds="[100,200][300,400]"/>
  <node text="" content-desc="Search" resource-id="com.android.launcher:id/search"
        class="android.widget.ImageButton" clickable="true" password="false" focused="false"
        bounds="[900,100][1000,200]"/>
  <node text="" class="android.view.View" clickable="false" bounds="[0,0][10,10]"/>
  <node text="" resource-id="com.example:id/pin" class="android.widget.EditText"
        clickable="true" focused="FOCUSED" password="PASSWORD" bounds="[100,1000][980,1100]"/>
</node></hierarchy>"""


def png(width: int = 1080, height: int = 2400, shade: int = 30) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (width, height), (shade, shade, shade)).save(buf, "PNG")
    return buf.getvalue()


class FakePhone:
    """Answers adb commands like a real phone and records what was run."""

    def __init__(self) -> None:
        self.commands: list[list[str]] = []
        self.locked = False
        self.focused_password = False
        self.devices = (
            f"List of devices attached\n{SERIAL}  device usb:1-1 model:Pixel_7 device:panther\n"
        )
        self.shade = 30

    def __call__(self, argv: list[str], **kwargs: Any) -> subprocess.CompletedProcess[bytes]:
        args = argv[1:]
        if args[:1] == ["-s"]:
            args = args[2:]
        self.commands.append(args)
        out = self._answer(args)
        if isinstance(out, tuple):
            return subprocess.CompletedProcess(argv, 1, b"", out[1].encode())
        return subprocess.CompletedProcess(argv, 0, out, b"")

    def _answer(self, args: list[str]) -> bytes | tuple[int, str]:
        cmd = " ".join(args)
        if cmd == "devices -l":
            return self.devices.encode()
        if cmd == "exec-out screencap -p":
            self.shade = (self.shade + 40) % 255  # every screenshot differs a little
            return png(shade=self.shade)
        if cmd == "exec-out uiautomator dump /dev/tty":
            xml = UI_XML.replace(
                'focused="FOCUSED"', f'focused="{str(self.focused_password).lower()}"'
            )
            xml = xml.replace('password="PASSWORD"', 'password="true"')
            return (xml + "UI hierchary dumped to: /dev/tty").encode()
        if cmd == "shell wm size":
            return b"Physical size: 1080x2400\n"
        if cmd == "shell dumpsys activity activities":
            return b"  topResumedActivity=ActivityRecord{1a2b u0 com.android.launcher/.Home t1}\n"
        if cmd == "shell dumpsys window":
            return f"  mDreamingLockscreen={str(self.locked).lower()}\n".encode()
        if cmd == "shell dumpsys power":
            return b"  mWakefulness=Awake\n"
        if cmd.startswith("shell cmd package query-activities"):
            return (
                b"com.google.android.calculator/com.android.calculator2.Calculator\n"
                b"com.whatsapp/.Main\n"
            )
        if cmd.startswith(("shell input", "shell monkey")):
            return b""
        if cmd.startswith("pair"):
            return b"Successfully paired to 192.168.1.5:41000\n"
        if cmd.startswith("connect"):
            return b"connected to 192.168.1.5:37000\n"
        return (1, f"unexpected adb command: {cmd}")


@pytest.fixture
def fake() -> FakePhone:
    return FakePhone()


@pytest.fixture
def phone(fake: FakePhone) -> AndroidPhone:
    return AndroidPhone(Adb("adb", runner=fake), SERIAL)


# --- adb and parsing --------------------------------------------------------------------------


def test_lists_devices_with_state_and_model(fake: FakePhone) -> None:
    fake.devices += "emulator-5554  unauthorized transport_id:2\n"
    phones = Adb("adb", runner=fake).devices()
    assert [(p.serial, p.state, p.model) for p in phones] == [
        (SERIAL, "device", "Pixel 7"),
        ("emulator-5554", "unauthorized", ""),
    ]


def test_missing_adb_explains_how_to_install() -> None:
    with pytest.raises(AdbError, match="winget install Google.PlatformTools"):
        Adb("definitely-not-adb-here").devices()


def test_parses_elements_keeping_password_and_skipping_noise() -> None:
    xml = UI_XML.replace("FOCUSED", "true").replace("PASSWORD", "true")
    elements = parse_elements(xml)
    assert [(e.element_id, e.kind, e.text) for e in elements] == [
        (0, "TextView", "Calculator"),
        (1, "ImageButton", "Search"),
        (2, "EditText", ""),
    ]
    assert elements[0].center == (200, 300) and elements[2].password and elements[2].focused


def test_text_is_quoted_for_the_phone_shell(fake: FakePhone, phone: AndroidPhone) -> None:
    assert quote_for_device_shell("it's") == "'it'\\''s'"
    phone.type_text("it's 5 & $HOME;")
    assert fake.commands[-1] == ["shell", "input", "text", "'it'\\''s%s5%s&%s$HOME;'"]
    for bad in ("namaste 🙏", "नमस्ते", "two\nlines"):
        with pytest.raises(AdbError, match="plain English"):
            phone.type_text(bad)


@pytest.mark.parametrize(
    "bad",
    [
        {"type": "open_app", "package": "com.x; rm -rf /"},
        {"type": "open_app", "package": "notapackage"},
        {"type": "press_key", "key": "power"},
        {"type": "swipe", "direction": "diagonal"},
        {"type": "shell", "command": "reboot"},
        {"type": "type_text", "text": ""},
    ],
)
def test_rejects_invalid_phone_actions(bad: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        phone_action(bad)


# --- executor ---------------------------------------------------------------------------------


def make_executor(phone: AndroidPhone, allowed: bool = True) -> PhoneExecutor:
    return PhoneExecutor(phone, threading.Event(), allowed=lambda: allowed)


async def test_taps_element_centers_and_swipes(fake: FakePhone, phone: AndroidPhone) -> None:
    ex = make_executor(phone)
    ex.elements = phone.elements()
    rec = await ex.run(phone_action({"type": "tap", "target": {"element_id": 0}}), "a")
    assert rec.status == "succeeded" and rec.type == "phone.tap"
    assert fake.commands[-1] == ["shell", "input", "tap", "200", "300"]
    await ex.run(phone_action({"type": "swipe", "direction": "up"}), "b")
    assert fake.commands[-1] == ["shell", "input", "swipe", "540", "1920", "540", "480", "300"]


async def test_refuses_to_type_into_password_fields(fake: FakePhone, phone: AndroidPhone) -> None:
    fake.focused_password = True
    rec = await make_executor(phone).run(phone_action({"type": "type_text", "text": "1234"}), "a")
    assert rec.status == "failed" and "password" in (rec.error or "")
    assert not any(c[:3] == ["shell", "input", "text"] for c in fake.commands)


async def test_opens_only_installed_apps(fake: FakePhone, phone: AndroidPhone) -> None:
    ex = make_executor(phone)
    rec = await ex.run(phone_action({"type": "open_app", "package": "com.evil.app"}), "a")
    assert rec.status == "failed" and "No app" in (rec.error or "")
    rec = await ex.run(phone_action({"type": "open_app", "package": "com.whatsapp"}), "b")
    assert rec.status == "succeeded" and fake.commands[-1][:4] == [
        "shell",
        "monkey",
        "-p",
        "com.whatsapp",
    ]


async def test_stop_and_phone_permission_stop_actions(phone: AndroidPhone) -> None:
    stopped = PhoneExecutor(phone, threading.Event(), allowed=lambda: False)
    rec = await stopped.run(phone_action({"type": "press_key", "key": "home"}), "a")
    assert rec.status == "stopped"
    ex = make_executor(phone)
    ex.stop_event.set()
    assert (
        await ex.run(phone_action({"type": "press_key", "key": "home"}), "b")
    ).status == "stopped"


# --- the agent on a phone ---------------------------------------------------------------------


def phone_agent(model: ScriptedModel, phone: AndroidPhone) -> tuple[Agent, list[Any]]:
    confirms: list[Any] = []

    async def confirm(actions: list[Any], reason: str, where: str | None) -> bool:
        confirms.append((actions, where))
        return True

    async def nothing(*_: Any) -> None:
        pass

    agent = Agent(
        model,
        "scripted",
        PhoneTarget(make_executor(phone), "Pixel 7"),
        confirm=confirm,
        emit_step=nothing,
        emit_progress=nothing,
        permitted=lambda: None,
        settle=nothing,
    )
    return agent, confirms


async def test_agent_runs_a_phone_task(fake: FakePhone, phone: AndroidPhone) -> None:
    model = ScriptedModel(
        [
            decision([{"type": "open_app", "package": "com.google.android.calculator"}]),
            decision([{"type": "tap", "target": {"x": 360, "y": 360}}], ok=True),
            decision(done=True, ok=True),
        ]
    )
    agent, confirms = phone_agent(model, phone)
    assert await agent.run(Task("t", "open the calculator", 5)) == ("succeeded", "All done.")
    assert confirms and confirms[0][1] == "Pixel 7"  # opening an app asks first, naming the phone
    # Screenshot is 324x720 (from 1080x2400): (360, 360) maps to (1200, 1200) -> clamped by scale
    assert ["shell", "input", "tap", "1200", "1200"] in fake.commands
    prompt = model.calls[0][1]["content"]
    assert "Phone: Pixel 7. App in front: com.android.launcher" in prompt
    assert "com.whatsapp" in prompt and "0: TextView 'Calculator'" in prompt
    assert "Android phone" in model.calls[0][0]["content"]


async def test_moving_screen_falls_back_to_the_screenshot(
    fake: FakePhone, phone: AndroidPhone
) -> None:
    real_answer = fake._answer

    def no_idle(args: list[str]) -> bytes | tuple[int, str]:
        if args[:2] == ["exec-out", "uiautomator"]:
            return b"ERROR: could not get idle state.\n"  # what an animated feed produces
        return real_answer(args)

    fake._answer = no_idle  # type: ignore[method-assign]
    model = ScriptedModel([decision(done=True)])
    agent, _ = phone_agent(model, phone)
    assert (await agent.run(Task("t", "x", 3)))[0] == "succeeded"
    assert "element list is unavailable" in model.calls[0][1]["content"]


async def test_locked_phone_stops_the_task(fake: FakePhone, phone: AndroidPhone) -> None:
    fake.locked = True
    agent, _ = phone_agent(ScriptedModel([]), phone)
    outcome, message = await agent.run(Task("t", "x", 3))
    assert outcome == "cancelled" and "Unlock it yourself" in message
    assert not any(c[:2] == ["shell", "input"] for c in fake.commands)


# --- over the WebSocket -----------------------------------------------------------------------


@pytest.fixture
def pclient(fake: FakePhone) -> Iterator[TestClient]:
    settings = Settings(auth_token=TOKEN, vision_model="scripted", _env_file=None)
    app = create_app(settings, ScriptedModel([decision(done=True)]))
    app.state.adb = Adb("adb", runner=fake)
    with TestClient(app) as c:
        yield c


def allow_phone(ws: Any, allowed: bool = True) -> None:
    ws.send_json(msg("permission.set", {"phone": allowed}))
    assert until(ws, lambda m: m["type"] == "permission.state")["payload"]["phone"] is allowed


def test_phone_devices_and_capture_need_permission(pclient: TestClient) -> None:
    with connect_authenticated(pclient) as ws:
        ws.send_json(msg("phone.devices.list"))
        p = ws.receive_json()["payload"]
        assert p["available"] and p["devices"] == [
            {"serial": SERIAL, "state": "device", "model": "Pixel 7"}
        ]
        ws.send_json(msg("phone.capture", {"serial": SERIAL}))
        assert ws.receive_json()["payload"]["code"] == "permission_denied"
        allow_phone(ws)
        ws.send_json(msg("phone.capture", {"serial": SERIAL}))
        frame = until(ws, lambda m: m["type"] == "phone.frame")["payload"]
        assert frame["front_app"] == "com.android.launcher" and frame["height"] == 1280
        assert frame["elements"][2]["password"] is True


def test_phone_console_and_task_over_ws(pclient: TestClient, fake: FakePhone) -> None:
    with connect_authenticated(pclient) as ws:
        ws.send_json(
            msg("task.start", {"instruction": "x", "max_steps": 3, "device": SERIAL}, "t1")
        )
        assert ws.receive_json()["payload"]["message"] == "Phone control is not allowed"
        allow_phone(ws)
        ws.send_json(
            msg(
                "phone.action.run",
                {"serial": SERIAL, "actions": [{"type": "press_key", "key": "home"}]},
                "b1",
            )
        )
        assert until(ws, lambda m: m["type"] == "action.done")["payload"]["status"] == "succeeded"
        assert fake.commands[-1] == ["shell", "input", "keyevent", "KEYCODE_HOME"]
        ws.send_json(
            msg("task.start", {"instruction": "x", "max_steps": 3, "device": SERIAL}, "t2")
        )
        done = until(
            ws, lambda m: m["type"] == "task.progress" and m["payload"]["status"] != "running"
        )
        assert done["payload"]["status"] == "succeeded"


def test_phone_permission_is_separate_from_desktop(pclient: TestClient) -> None:
    state = pclient.app.state  # type: ignore[attr-defined]
    with connect_authenticated(pclient) as ws:
        allow_phone(ws)
        ws.send_json(msg("permission.set", {"automation": True}))
        until(ws, lambda m: m["type"] == "permission.state")
        allow_phone(ws, False)  # revoking the phone must not freeze desktop actions
        assert not state.executor.stop_event.is_set()
        allow_phone(ws)
        ws.send_json(msg("automation.stop"))  # the emergency stop revokes the phone too
        p = until(ws, lambda m: m["type"] == "permission.state")["payload"]
        assert p["phone"] is False and p["automation"] is False


def test_unknown_phone_fails_the_task_clearly(pclient: TestClient) -> None:
    with connect_authenticated(pclient) as ws:
        allow_phone(ws)
        ws.send_json(msg("task.start", {"instruction": "x", "max_steps": 3, "device": "nope"}, "t"))
        done = until(ws, lambda m: m["type"] == "task.progress")["payload"]
        assert (done["status"], done["message"]) == ("failed", "Phone nope is not connected")


def test_wireless_pairing(pclient: TestClient, fake: FakePhone) -> None:
    with connect_authenticated(pclient) as ws:
        payload = {
            "host": "192.168.1.5",
            "pair_port": 41000,
            "code": "123456",
            "connect_port": 37000,
        }
        ws.send_json(msg("phone.pair", payload))
        assert until(ws, lambda m: m["type"] == "phone.devices")["payload"]["available"]
    assert ["pair", "192.168.1.5:41000", "123456"] in fake.commands
    assert ["connect", "192.168.1.5:37000"] in fake.commands
    assert json.dumps(payload)  # pairing input validated by the schema (6-digit code, ports)


# --- a real phone (opt-in: OPENSKYDIVE_TEST_PHONE=1, one unlocked phone with USB debugging) ----

REAL_PHONE = __import__("os").environ.get("OPENSKYDIVE_TEST_PHONE") == "1"


@pytest.mark.skipif(not REAL_PHONE, reason="needs a real phone; set OPENSKYDIVE_TEST_PHONE=1")
async def test_real_phone_round_trip() -> None:
    adb = Adb()
    ready = [p for p in adb.devices() if p.state == "device"]
    assert ready, "connect an unlocked phone with USB debugging allowed"
    phone = AndroidPhone(adb, ready[0].serial)
    phone.check_usable()
    assert Image.open(io.BytesIO(phone.screenshot_png())).width > 0
    assert phone.screen_size()[0] > 0 and phone.elements()
    ex = make_executor(phone)
    assert (
        await ex.run(phone_action({"type": "press_key", "key": "home"}), "h")
    ).status == "succeeded"
    calculators = [a for a in phone.launcher_apps() if "calculator" in a]
    if calculators:
        rec = await ex.run(phone_action({"type": "open_app", "package": calculators[0]}), "c")
        assert rec.status == "succeeded", rec.error
        await ex.run(phone_action({"type": "wait", "seconds": 1.5}), "w")
        assert phone.front_app() == calculators[0]
        await ex.run(phone_action({"type": "press_key", "key": "home"}), "back home")
