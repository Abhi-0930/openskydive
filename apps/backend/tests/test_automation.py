import asyncio
import os
import threading
from collections.abc import AsyncIterator, Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import pytest
from fastapi.testclient import TestClient
from pydantic import TypeAdapter, ValidationError

from app.automation import desktop
from app.automation.actions import Action
from app.automation.executor import Executor, audit_args
from tests.conftest import TOKEN
from tests.test_screen import msg
from tests.test_vision import until
from tests.test_ws import connect_authenticated

action = TypeAdapter(Action).validate_python
REAL_INPUT = os.environ.get("OPENSKYDIVE_TEST_REAL_INPUT") == "1"


# --- validation (the trust boundary) ----------------------------------------------------------


@pytest.mark.parametrize(
    "bad",
    [
        {"type": "run_shell", "command": "dir"},
        {"type": "open_application", "name": "cmd"},
        {"type": "browser_navigate", "url": "file:///C:/Windows/win.ini"},
        {"type": "browser_navigate", "url": "javascript:alert(1)"},
        {"type": "hotkey", "keys": ["s"]},
        {"type": "hotkey", "keys": ["ctrl", "ctrl", "s"]},
        {"type": "hotkey", "keys": ["ctrl", "shift"]},
        {"type": "focus_window"},
        {"type": "focus_window", "window_handle": 1, "title_contains": "x"},
        {"type": "click", "target": {"x": 99999, "y": 0}},
        {"type": "press_key", "key": "printscreen"},
        {"type": "wait", "seconds": 120},
        {"type": "type_text", "text": "x", "extra": 1},
    ],
)
def test_rejects_invalid_actions(bad: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        action(bad)


def test_accepts_valid_actions() -> None:
    assert action({"type": "hotkey", "keys": ["Ctrl", "Shift", "T"]}).keys == ["ctrl", "shift", "t"]  # type: ignore[union-attr]
    assert action({"type": "click", "target": {"element_id": 3}}).target.element_id == 3  # type: ignore[union-attr]


def test_audit_log_redacts_private_content() -> None:
    assert audit_args(action({"type": "type_text", "text": "my password"})) == {
        "text": "<11 chars>"
    }
    nav = action({"type": "browser_navigate", "url": "https://mail.example.com/inbox?q=secret"})
    assert audit_args(nav) == {"url": "mail.example.com"}


# --- permission, batches and stop over the WebSocket ------------------------------------------


def allow(ws: Any, automation: bool = True) -> None:
    ws.send_json(msg("permission.set", {"automation": automation}))
    assert ws.receive_json()["payload"]["automation"] is automation


def run(ws: Any, actions: list[dict[str, Any]], id_: str = "b1") -> None:
    ws.send_json(msg("action.run", {"actions": actions}, id_))


def test_actions_require_permission(client: TestClient) -> None:
    with connect_authenticated(client) as ws:
        run(ws, [{"type": "wait", "seconds": 0.05}])
        err = ws.receive_json()["payload"]
        assert (err["code"], err["reply_to"]) == ("permission_denied", "b1")


def test_capture_action_also_needs_screen_permission(client: TestClient) -> None:
    with connect_authenticated(client) as ws:
        allow(ws)
        run(ws, [{"type": "capture_screen"}])
        assert ws.receive_json()["payload"]["message"] == "Screen capture is not allowed"


def test_invalid_action_reports_where_without_echoing_input(client: TestClient) -> None:
    with connect_authenticated(client) as ws:
        run(ws, [{"type": "open_application", "name": "secret-tool"}])
        err = ws.receive_json()["payload"]
        assert err["code"] == "invalid_message"
        assert "payload.actions.0" in err["message"] and "secret-tool" not in err["message"]


def test_batch_runs_in_order_and_stops_at_first_failure(client: TestClient) -> None:
    with connect_authenticated(client) as ws:
        allow(ws)
        run(
            ws,
            [
                {"type": "get_active_window"},
                {"type": "click", "target": {"element_id": 0}},  # nothing inspected yet
                {"type": "wait", "seconds": 0.05},
            ],
        )
        first, second = ws.receive_json()["payload"], ws.receive_json()["payload"]
        assert first["record"]["status"] == "succeeded" and first["record"]["risk"] == "read"
        assert second["record"]["status"] == "failed"
        assert "inspect_ui_elements first" in second["record"]["error"]
        assert ws.receive_json()["payload"] == {"batch_id": "b1", "status": "failed"}


def test_ws_stop_interrupts_and_revokes(client: TestClient) -> None:
    with connect_authenticated(client) as ws:
        allow(ws)
        run(ws, [{"type": "wait", "seconds": 10}, {"type": "wait", "seconds": 0.05}])
        ws.send_json(msg("automation.stop"))
        assert ws.receive_json()["payload"]["automation"] is False
        rec = until(ws, lambda m: m["type"] == "action.result")["payload"]["record"]
        assert rec["status"] == "stopped" and rec["duration_ms"] < 5000
        assert ws.receive_json()["payload"]["status"] == "stopped"
        run(ws, [{"type": "wait", "seconds": 0.05}], "b2")
        assert ws.receive_json()["payload"]["code"] == "permission_denied"
        allow(ws)  # re-granting clears the stop
        run(ws, [{"type": "wait", "seconds": 0.05}], "b3")
        assert until(ws, lambda m: m["type"] == "action.done")["payload"]["status"] == "succeeded"


def test_http_stop_needs_token_and_notifies_sessions(client: TestClient) -> None:
    with connect_authenticated(client) as ws:
        allow(ws)
        assert client.post("/automation/stop").status_code == 401
        assert (
            client.post("/automation/stop", headers={"Authorization": "Bearer nope"}).status_code
            == 401
        )
        res = client.post("/automation/stop", headers={"Authorization": f"Bearer {TOKEN}"})
        assert res.status_code == 204
        assert ws.receive_json()["payload"] == {
            "screen_capture": False,
            "automation": False,
            "phone": False,
            "cloud": False,
        }


def test_busy_while_another_batch_runs(client: TestClient) -> None:
    with connect_authenticated(client) as ws:
        allow(ws)
        run(ws, [{"type": "wait", "seconds": 0.5}], "b1")
        run(ws, [{"type": "wait", "seconds": 0.05}], "b2")
        err = until(ws, lambda m: m["type"] == "error")["payload"]
        assert (err["code"], err["reply_to"]) == ("busy", "b2")


# --- read-only desktop actions (safe on any desktop) ------------------------------------------


@pytest.fixture
async def executor() -> AsyncIterator[Executor]:
    ex = Executor(browser_headless=True)
    yield ex
    await ex.close()


async def test_list_windows_and_inspect_foreground(executor: Executor) -> None:
    rec = await executor.run(action({"type": "list_windows"}), "a")
    assert rec.status == "succeeded" and rec.result and rec.result["windows"]
    rec = await executor.run(action({"type": "inspect_ui_elements", "max_elements": 20}), "b")
    assert rec.status == "succeeded", rec.error
    assert rec.result is not None and len(rec.result["elements"]) <= 20


async def test_focus_unknown_window_fails_cleanly(executor: Executor) -> None:
    rec = await executor.run(action({"type": "focus_window", "window_handle": 1}), "a")
    assert (rec.status, rec.error) == ("failed", "No window with handle 1")


# --- browser (headless Edge against a local page) ---------------------------------------------

PAGE = b"""<!doctype html><title>start</title>
<input id="q"><button id="go" onclick="document.title='clicked:'+q.value">Go</button>"""


PAGE_OVERRIDE: list[bytes | None] = [None]


@pytest.fixture
def local_site() -> Iterator[str]:
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write(PAGE_OVERRIDE[0] or PAGE)

        def log_message(self, *args: Any) -> None:
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}/"
    server.shutdown()


async def test_browser_navigate_type_click(executor: Executor, local_site: str) -> None:
    rec = await executor.run(action({"type": "browser_navigate", "url": local_site}), "a")
    assert rec.status == "succeeded", rec.error
    assert rec.result == {"url": local_site, "title": "start"}
    rec = await executor.run(
        action({"type": "browser_type", "selector": "#q", "text": "hello"}), "b"
    )
    assert rec.status == "succeeded", rec.error
    rec = await executor.run(action({"type": "browser_click", "selector": "#go"}), "c")
    assert rec.result and rec.result["title"] == "clicked:hello"
    rec = await executor.run(action({"type": "browser_click", "selector": "#missing"}), "d")
    assert rec.status == "failed" and rec.error


# --- real mouse and keyboard (opt-in: OPENSKYDIVE_TEST_REAL_INPUT=1) --------------------------


@pytest.mark.skipif(
    not REAL_INPUT, reason="moves the real mouse; set OPENSKYDIVE_TEST_REAL_INPUT=1"
)
async def test_move_mouse_and_restore(executor: Executor) -> None:
    original = desktop.cursor_pos()
    try:
        rec = await executor.run(action({"type": "move_mouse", "x": 400, "y": 300}), "a")
        assert rec.status == "succeeded" and desktop.cursor_pos() == (400, 300)
    finally:
        desktop.move(*original)


TYPING_PAGE = (
    b"""<!doctype html><title>osd-real-input-test</title><textarea id="t" autofocus></textarea>"""
)


@pytest.mark.skipif(not REAL_INPUT, reason="types for real; set OPENSKYDIVE_TEST_REAL_INPUT=1")
async def test_real_keyboard_into_own_browser_window(local_site: str) -> None:
    """Real OS keystrokes into a window we own (fresh browser profile), never a user's app."""
    ex = Executor(browser_headless=False)
    try:
        PAGE_OVERRIDE[0] = TYPING_PAGE
        steps: list[dict[str, Any]] = [
            {"type": "browser_navigate", "url": local_site},
            {"type": "focus_window", "title_contains": "osd-real-input-test"},
            {"type": "type_text", "text": "Hello {OpenSkydive} 100% + (ok) ~^"},
            {"type": "press_key", "key": "enter"},
            {"type": "type_text", "text": "line2"},
        ]
        for i, step in enumerate(steps):
            rec = await ex.run(action(step), f"s{i}")
            assert rec.status == "succeeded", (step, rec.error)
        value = await _read_textarea(ex)
        assert value == "Hello {OpenSkydive} 100% + (ok) ~^\nline2"  # specials survived

        replace: list[dict[str, Any]] = [
            {"type": "hotkey", "keys": ["ctrl", "a"]},
            {"type": "type_text", "text": "replaced"},
        ]
        for i, step in enumerate(replace):
            assert (await ex.run(action(step), f"h{i}")).status == "succeeded"
        assert await _read_textarea(ex) == "replaced"
    finally:
        PAGE_OVERRIDE[0] = None
        await ex.close()


async def _read_textarea(ex: Executor) -> str:
    loop = asyncio.get_running_loop()
    page = ex._browser._get_page  # test-only peek, on the automation thread
    return await loop.run_in_executor(ex._pool, lambda: page().input_value("#t"))
