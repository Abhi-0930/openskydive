from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

import pytest
from fastapi.testclient import TestClient
from starlette.testclient import WebSocketTestSession
from starlette.websockets import WebSocketDisconnect

from app.api.ws import CLOSE_FORBIDDEN_ORIGIN, CLOSE_HANDSHAKE_TIMEOUT, CLOSE_UNAUTHORIZED
from app.schemas.messages import PROTOCOL_VERSION
from tests.conftest import TOKEN


def hello(token: str = TOKEN, protocol_version: int = PROTOCOL_VERSION) -> dict[str, Any]:
    return {
        "type": "hello",
        "id": "h1",
        "ts": 0,
        "payload": {"token": token, "protocol_version": protocol_version, "client": "pytest"},
    }


def ping(msg_id: str) -> dict[str, Any]:
    return {"type": "ping", "id": msg_id, "ts": 1, "payload": {}}


def expect_close(ws: WebSocketTestSession, code: int) -> None:
    with pytest.raises(WebSocketDisconnect) as exc:
        ws.receive_json()
    assert exc.value.code == code


@contextmanager
def connect_authenticated(client: TestClient) -> Iterator[WebSocketTestSession]:
    with client.websocket_connect("/ws") as ws:
        ws.send_json(hello())
        welcome = ws.receive_json()
        assert welcome["type"] == "welcome"
        assert welcome["payload"]["protocol_version"] == PROTOCOL_VERSION
        state = ws.receive_json()
        assert state["type"] == "permission.state"
        assert state["payload"] == {
            "screen_capture": False,
            "automation": False,
            "phone": False,
            "cloud": False,
        }
        yield ws


def test_welcome_then_ping_pong(client: TestClient) -> None:
    with connect_authenticated(client) as ws:
        ws.send_json(ping("p1"))
        pong = ws.receive_json()
        assert pong["type"] == "pong"
        assert pong["payload"]["ping_id"] == "p1"


def test_rejects_wrong_token(client: TestClient) -> None:
    with client.websocket_connect("/ws") as ws:
        ws.send_json(hello(token="wrong-token-wrong-token"))
        err = ws.receive_json()
        assert err["type"] == "error"
        assert err["payload"]["code"] == "unauthorized"
        expect_close(ws, CLOSE_UNAUTHORIZED)


def test_rejects_non_hello_first_message(client: TestClient) -> None:
    with client.websocket_connect("/ws") as ws:
        ws.send_json(ping("p1"))
        assert ws.receive_json()["payload"]["code"] == "unauthorized"
        expect_close(ws, CLOSE_UNAUTHORIZED)


def test_rejects_protocol_mismatch(client: TestClient) -> None:
    with client.websocket_connect("/ws") as ws:
        ws.send_json(hello(protocol_version=PROTOCOL_VERSION + 1))
        assert ws.receive_json()["payload"]["code"] == "protocol_mismatch"
        expect_close(ws, CLOSE_UNAUTHORIZED)


def test_handshake_timeout(client: TestClient) -> None:
    with client.websocket_connect("/ws") as ws:
        assert ws.receive_json()["payload"]["code"] == "handshake_timeout"
        expect_close(ws, CLOSE_HANDSHAKE_TIMEOUT)


@pytest.mark.parametrize(
    "origin", ["https://evil.example", "null", "http://localhost.evil.example"]
)
def test_rejects_foreign_origin(client: TestClient, origin: str) -> None:
    with pytest.raises(WebSocketDisconnect) as exc:
        with client.websocket_connect("/ws", headers={"origin": origin}):
            pass
    assert exc.value.code == CLOSE_FORBIDDEN_ORIGIN


@pytest.mark.parametrize("origin", ["file://", "http://localhost:5173"])
def test_allows_app_origins(client: TestClient, origin: str) -> None:
    with client.websocket_connect("/ws", headers={"origin": origin}) as ws:
        ws.send_json(hello())
        assert ws.receive_json()["type"] == "welcome"


def test_invalid_message_keeps_session(client: TestClient) -> None:
    with connect_authenticated(client) as ws:
        ws.send_text("not json")
        assert ws.receive_json()["payload"]["code"] == "invalid_message"
        ws.send_bytes(b"\x00")
        assert ws.receive_json()["payload"]["code"] == "invalid_message"
        ws.send_json(ping("p2"))
        assert ws.receive_json()["type"] == "pong"


def test_cancel_unknown_task(client: TestClient) -> None:
    with connect_authenticated(client) as ws:
        ws.send_json({"type": "task.cancel", "id": "c1", "ts": 1, "payload": {"task_id": "t1"}})
        err = ws.receive_json()
        assert err["payload"] == {
            "code": "unknown_task",
            "message": "No task 't1'",
            "reply_to": "c1",
        }


def test_second_hello_is_rejected(client: TestClient) -> None:
    with connect_authenticated(client) as ws:
        ws.send_json(hello())
        assert ws.receive_json()["payload"]["code"] == "already_authenticated"
