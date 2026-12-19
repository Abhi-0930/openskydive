import asyncio
import json
from collections.abc import AsyncIterator, Callable, Iterator
from typing import Any

import httpx2
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from starlette.testclient import WebSocketTestSession

from app.config import Settings
from app.main import create_app
from app.models.base import ModelError
from app.models.ollama import OllamaProvider
from tests.conftest import TOKEN
from tests.test_screen import grant, msg
from tests.test_ws import connect_authenticated

ANSWER = {"answer": "A code editor is open.", "observations": ["VS Code", "dark theme"]}


class FakeOllama:
    """Minimal Ollama HTTP API: two models, a scripted /api/chat stream."""

    def __init__(self) -> None:
        self.chat_requests: list[dict[str, Any]] = []
        self.chat_chunks: list[str] = [json.dumps(ANSWER)[:10], json.dumps(ANSWER)[10:]]
        self.chat_status = 200
        self.chat_delay_s = 0.0
        self.down = False
        self.tags_delay_s = 0.0
        self.loads: list[dict[str, Any]] = []

    async def handler(self, request: httpx2.Request) -> httpx2.Response:
        if self.down:
            raise httpx2.ConnectError("connection refused", request=request)
        if request.url.path == "/api/tags":
            await asyncio.sleep(self.tags_delay_s)
            models = [{"name": "vlm:3b", "size": 3_000}, {"name": "text:8b", "size": 8_000}]
            return httpx2.Response(200, json={"models": models})
        if request.url.path == "/api/show":
            name = json.loads(request.content)["model"]
            caps = {
                "vlm:3b": ["completion", "vision"],
                "think:4b": ["completion", "vision", "thinking"],
            }.get(name, ["completion", "tools"])
            info = {"general.architecture": "x", "x.context_length": 32768}
            return httpx2.Response(200, json={"capabilities": caps, "model_info": info})
        if request.url.path == "/api/generate":
            self.loads.append(json.loads(request.content))
            return httpx2.Response(200, json={"done": True})
        if request.url.path == "/api/chat":
            self.chat_requests.append(json.loads(request.content))
            if self.chat_status != 200:
                return httpx2.Response(self.chat_status, json={"error": "model 'x' not found"})
            return httpx2.Response(200, content=self._stream())
        return httpx2.Response(404)

    async def _stream(self) -> AsyncIterator[bytes]:
        for text in self.chat_chunks:
            await asyncio.sleep(self.chat_delay_s)
            yield (json.dumps({"message": {"content": text}, "done": False}) + "\n").encode()
        yield (json.dumps({"message": {"content": ""}, "done": True}) + "\n").encode()


@pytest.fixture
def ollama() -> FakeOllama:
    return FakeOllama()


@pytest.fixture
def vclient(ollama: FakeOllama) -> Iterator[TestClient]:
    settings = Settings(auth_token=TOKEN, _env_file=None)
    provider = OllamaProvider("http://ollama.test", transport=httpx2.MockTransport(ollama.handler))
    with TestClient(create_app(settings, provider)) as c:
        yield c


def until(ws: WebSocketTestSession, pred: Callable[[dict[str, Any]], bool]) -> dict[str, Any]:
    """Skip streamed deltas etc. until a message matching pred arrives."""
    while True:
        m: dict[str, Any] = ws.receive_json()
        if pred(m):
            return m


def select_vlm(ws: WebSocketTestSession) -> None:
    ws.send_json(msg("model.select", {"name": "vlm:3b"}))
    assert until(ws, lambda m: m["type"] == "models")["payload"]["selected"] == "vlm:3b"


def test_lists_models_with_reported_capabilities(vclient: TestClient) -> None:
    with connect_authenticated(vclient) as ws:
        ws.send_json(msg("models.list"))
        p = ws.receive_json()["payload"]
        assert p["available"] is True and p["selected"] is None
        by_name = {m["name"]: m for m in p["models"]}
        assert by_name["vlm:3b"] == {
            "name": "vlm:3b",
            "size_bytes": 3000,
            "vision": True,
            "tools": False,
            "context_length": 32768,
            "cloud": False,
            "provider": "Ollama",
        }
        assert by_name["text:8b"]["vision"] is False


def test_reports_ollama_unreachable(vclient: TestClient, ollama: FakeOllama) -> None:
    ollama.down = True
    with connect_authenticated(vclient) as ws:
        ws.send_json(msg("models.list"))
        p = ws.receive_json()["payload"]
        assert p["available"] is False and "not reachable" in p["error"]


def test_select_rejects_text_only_and_missing_models(vclient: TestClient) -> None:
    with connect_authenticated(vclient) as ws:
        for name in ("text:8b", "nope:1b"):
            ws.send_json(msg("model.select", {"name": name}))
            assert ws.receive_json()["payload"]["code"] == "model_unsupported"
        select_vlm(ws)


def test_ask_requires_permission_and_model(vclient: TestClient) -> None:
    with connect_authenticated(vclient) as ws:
        ws.send_json(msg("vision.ask", {"question": "What is open?"}))
        assert ws.receive_json()["payload"]["code"] == "permission_denied"
        grant(ws)
        ws.send_json(msg("vision.ask", {"question": "What is open?"}))
        assert ws.receive_json()["payload"]["code"] == "model_unsupported"


def test_ask_streams_then_returns_structured_answer(
    vclient: TestClient, ollama: FakeOllama
) -> None:
    with connect_authenticated(vclient) as ws:
        grant(ws)
        select_vlm(ws)
        ws.send_json(msg("vision.ask", {"question": "What is open?", "max_width": 640}, "q1"))
        deltas = [ws.receive_json() for _ in ollama.chat_chunks]
        assert [d["type"] for d in deltas] == ["vision.delta"] * 2
        assert "".join(d["payload"]["text"] for d in deltas) == json.dumps(ANSWER)
        answer = ws.receive_json()
        assert answer["type"] == "vision.answer"
        p = answer["payload"]
        assert (p["request_id"], p["model"], p["answer"]) == ("q1", "vlm:3b", ANSWER["answer"])
        assert p["observations"] == ANSWER["observations"] and p["image_width"] <= 640

    req = ollama.chat_requests[0]
    assert req["model"] == "vlm:3b" and req["stream"] is True
    assert req["options"] == {"num_predict": 1024}  # runaway generation is capped
    assert req["keep_alive"] == "30m"  # stays loaded between questions
    assert ollama.loads == [{"model": "vlm:3b", "keep_alive": "30m"}]  # preloaded on select
    assert "think" not in req  # only sent to models that report thinking
    assert req["format"]["required"] == ["answer", "observations"]
    system, user = req["messages"]
    assert "untrusted" in system["content"]
    assert user["content"] == "What is open?" and len(user["images"]) == 1


def test_follow_up_questions_carry_history(vclient: TestClient, ollama: FakeOllama) -> None:
    ollama.chat_chunks = [json.dumps(ANSWER)]
    with connect_authenticated(vclient) as ws:
        grant(ws)
        select_vlm(ws)
        for q in ("What is open?", "And what theme?"):
            ollama.chat_chunks = [json.dumps(ANSWER)]
            ws.send_json(msg("vision.ask", {"question": q}, q))
            until(ws, lambda m: m["type"] == "vision.answer")
    second = ollama.chat_requests[1]["messages"]
    assert [m["role"] for m in second] == ["system", "user", "assistant", "user"]
    assert second[1] == {"role": "user", "content": "What is open?"}  # no old screenshot resent
    assert second[2]["content"] == ANSWER["answer"]
    assert second[3]["content"] == "And what theme?" and len(second[3]["images"]) == 1


def test_non_json_output_falls_back_to_text(vclient: TestClient, ollama: FakeOllama) -> None:
    ollama.chat_chunks = ["Just ", "plain text"]
    with connect_authenticated(vclient) as ws:
        grant(ws)
        select_vlm(ws)
        ws.send_json(msg("vision.ask", {"question": "?"}))
        p = until(ws, lambda m: m["type"] == "vision.answer")["payload"]
        assert (p["answer"], p["observations"]) == ("Just plain text", [])


def test_model_error_is_reported(vclient: TestClient, ollama: FakeOllama) -> None:
    ollama.chat_status = 404
    with connect_authenticated(vclient) as ws:
        grant(ws)
        select_vlm(ws)
        ws.send_json(msg("vision.ask", {"question": "?"}, "q2"))
        err = ws.receive_json()["payload"]
        assert err == {"code": "model_error", "message": "model 'x' not found", "reply_to": "q2"}


def test_cancel_and_busy(vclient: TestClient, ollama: FakeOllama) -> None:
    ollama.chat_chunks = ["a", "b", "c"]
    ollama.chat_delay_s = 0.5
    with connect_authenticated(vclient) as ws:
        grant(ws)
        select_vlm(ws)
        ws.send_json(msg("vision.ask", {"question": "?"}, "q3"))
        ws.send_json(msg("vision.ask", {"question": "again?"}, "q4"))
        busy = until(ws, lambda m: m["type"] == "error")["payload"]
        assert (busy["code"], busy["reply_to"]) == ("busy", "q4")

        ws.send_json(msg("task.cancel", {"task_id": "q3"}, "c1"))
        progress = until(ws, lambda m: m["type"] == "task.progress")["payload"]
        assert progress == {"task_id": "q3", "status": "cancelled", "message": ""}
        ws.send_json(msg("ping", id_="after"))
        assert until(ws, lambda m: m["type"] != "vision.delta")["type"] == "pong"


def test_slow_ollama_does_not_block_other_messages(vclient: TestClient, ollama: FakeOllama) -> None:
    ollama.tags_delay_s = 1.0
    with connect_authenticated(vclient) as ws:
        ws.send_json(msg("models.list"))
        ws.send_json(msg("ping", id_="p"))
        assert ws.receive_json()["type"] == "pong"
        assert ws.receive_json()["type"] == "models"


async def test_thinking_models_get_think_false(ollama: FakeOllama) -> None:
    provider = OllamaProvider("http://ollama.test", transport=httpx2.MockTransport(ollama.handler))
    try:
        assert [t async for t in provider.chat_stream("think:4b", [])]
        assert ollama.chat_requests[-1]["think"] is False
    finally:
        await provider.aclose()


async def test_reasoning_only_reply_is_a_clear_error() -> None:
    async def handler(request: httpx2.Request) -> httpx2.Response:
        lines = [
            {"message": {"content": "", "thinking": "Let me think about the screen..."}},
            {"message": {"content": ""}, "done": True},
        ]
        return httpx2.Response(200, content="".join(json.dumps(x) + "\n" for x in lines))

    provider = OllamaProvider("http://ollama.test", transport=httpx2.MockTransport(handler))
    provider._thinking["think:4b"] = True
    try:
        with pytest.raises(ModelError, match="only produced hidden reasoning"):
            [t async for t in provider.chat_stream("think:4b", [])]
    finally:
        await provider.aclose()


def test_remote_model_server_needs_consent() -> None:
    with pytest.raises(ValidationError, match="ALLOW_REMOTE_MODELS"):
        Settings(auth_token=TOKEN, ollama_url="http://10.0.0.5:11434", _env_file=None)
    s = Settings(
        auth_token=TOKEN,
        ollama_url="http://10.0.0.5:11434",
        allow_remote_models=True,
        _env_file=None,
    )
    assert s.allow_remote_models
