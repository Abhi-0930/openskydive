import base64
import io
from typing import Any

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from starlette.testclient import WebSocketTestSession

from app.perception.capture import capture, list_monitors
from app.perception.windows import get_active_window
from tests.test_ws import connect_authenticated as session
from tests.test_ws import hello


def msg(type_: str, payload: dict[str, Any] | None = None, id_: str = "m1") -> dict[str, Any]:
    return {"type": type_, "id": id_, "ts": 0, "payload": payload or {}}


def grant(ws: WebSocketTestSession, allowed: bool = True) -> None:
    ws.send_json(msg("permission.set", {"screen_capture": allowed}))
    assert ws.receive_json()["payload"] == {
        "screen_capture": allowed,
        "automation": False,
        "phone": False,
        "cloud": False,
    }


def test_capture_downscales_and_encodes_jpeg() -> None:
    frame = capture(1, 640, 60)
    img = Image.open(io.BytesIO(frame.jpeg))
    assert img.format == "JPEG"
    assert (img.width, img.height) == (frame.width, frame.height)
    assert frame.width <= 640
    assert frame.monitor.index == 1


def test_capture_rejects_unknown_monitor() -> None:
    with pytest.raises(IndexError):
        capture(len(list_monitors()), 640, 60)


def test_active_window_does_not_crash() -> None:
    w = get_active_window()
    assert w is None or w.width >= 0


def test_capture_denied_until_granted(client: TestClient) -> None:
    with session(client) as ws:
        ws.send_json(msg("screen.capture", {"monitor": 1}))
        err = ws.receive_json()["payload"]
        assert (err["code"], err["reply_to"]) == ("permission_denied", "m1")

        ws.send_json(msg("screen.stream.start", {"monitor": 1}))
        assert ws.receive_json()["payload"]["code"] == "permission_denied"


def test_capture_after_grant_returns_frame(client: TestClient) -> None:
    with session(client) as ws:
        grant(ws)
        ws.send_json(msg("screen.capture", {"monitor": 1, "max_width": 800}, id_="c1"))
        frame = ws.receive_json()
        assert frame["type"] == "screen.frame"
        p = frame["payload"]
        assert p["reply_to"] == "c1" and p["width"] <= 800 and p["mime"] == "image/jpeg"
        assert Image.open(io.BytesIO(base64.b64decode(p["data"]))).width == p["width"]


def test_invalid_monitor_and_options(client: TestClient) -> None:
    with session(client) as ws:
        grant(ws)
        ws.send_json(msg("screen.capture", {"monitor": 99}))
        assert ws.receive_json()["payload"]["code"] == "invalid_monitor"
        ws.send_json(msg("screen.capture", {"max_width": 10_000}))
        assert ws.receive_json()["payload"]["code"] == "invalid_message"


def test_monitors_list(client: TestClient) -> None:
    with session(client) as ws:
        ws.send_json(msg("monitors.list"))
        monitors = ws.receive_json()["payload"]["monitors"]
        assert monitors[0]["index"] == 0 and len(monitors) >= 2


def test_permission_is_app_wide_and_survives_reconnect(client: TestClient) -> None:
    with session(client) as ws:
        grant(ws)
    with client.websocket_connect("/ws") as ws:
        ws.send_json(hello())
        ws.receive_json()
        assert ws.receive_json()["payload"] == {
            "screen_capture": True,
            "automation": False,
            "phone": False,
            "cloud": False,
        }


def test_change_detection() -> None:
    from PIL import Image

    from app.perception.watch import changed, difference

    black, grey = Image.new("L", (64, 40), 0), Image.new("L", (64, 40), 40)
    assert difference(black, black) == 0 and not changed(black, black)
    assert changed(black, grey)


async def test_settle_returns_within_timeout() -> None:
    from app.perception.watch import wait_until_settled

    waited = await wait_until_settled(timeout_s=1.5, interval_s=0.1)
    assert 0 < waited <= 1.5


def test_watch_needs_permission_then_reports_baseline(client: TestClient) -> None:
    with session(client) as ws:
        ws.send_json(msg("screen.watch.start", {"monitor": 1, "interval_ms": 250}))
        assert ws.receive_json()["payload"]["code"] == "permission_denied"
        grant(ws)
        ws.send_json(msg("screen.watch.start", {"monitor": 1, "interval_ms": 250}))
        first = ws.receive_json()
        assert first["type"] == "screen.changed" and first["payload"]["window_changed"] is True
        ws.send_json(msg("permission.set", {"screen_capture": False}))  # revoking stops watching
        while (m := ws.receive_json())["type"] == "screen.changed":
            pass
        assert m["type"] == "permission.state"


def test_stream_sends_frames_and_revoke_stops_it(client: TestClient) -> None:
    with session(client) as ws:
        grant(ws)
        ws.send_json(
            msg("screen.stream.start", {"monitor": 1, "max_width": 320, "interval_ms": 250})
        )
        for _ in range(2):
            frame = ws.receive_json()
            assert frame["type"] == "screen.frame" and frame["payload"]["reply_to"] is None
        ws.send_json(msg("permission.set", {"screen_capture": False}))
        # Frames already in flight may arrive before the state change; nothing after it.
        while (m := ws.receive_json())["type"] == "screen.frame":
            pass
        assert m["payload"] == {
            "screen_capture": False,
            "automation": False,
            "phone": False,
            "cloud": False,
        }
        ws.send_json(msg("ping", id_="after"))
        assert ws.receive_json()["type"] == "pong"
