import base64
import io
import json
from collections.abc import Iterator
from typing import Any

import anthropic
import httpx2
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app.agent.models import AgentDecision, PhoneDecision
from app.config import Settings
from app.main import create_app
from app.models.base import ModelError, ModelInfo
from app.models.claude import ClaudeProvider, ModelRouter, to_claude_messages, to_claude_schema
from app.schemas.messages import VisionResult
from tests.conftest import TOKEN
from tests.test_agent import ScriptedModel
from tests.test_screen import grant, msg
from tests.test_vision import until
from tests.test_ws import connect_authenticated

UNSUPPORTED = {"oneOf", "discriminator", "minimum", "maximum", "minLength", "maxLength", "maxItems"}


def walk(node: Any) -> Iterator[dict[str, Any]]:
    if isinstance(node, dict):
        yield node
        for v in node.values():
            yield from walk(v)
    elif isinstance(node, list):
        for v in node:
            yield from walk(v)


@pytest.mark.parametrize("model", [AgentDecision, PhoneDecision, VisionResult])
def test_schemas_fit_structured_output_limits(model: Any) -> None:
    schema = to_claude_schema(model.model_json_schema(mode="serialization"))
    nodes = list(walk(schema))
    assert not any(UNSUPPORTED & n.keys() for n in nodes)
    objects = [n for n in nodes if n.get("type") == "object"]
    assert objects and all(n["additionalProperties"] is False for n in objects)
    # Documented caps: <= 16 union-typed parameters, <= 24 optional ones (we have none).
    unions = sum(1 for n in nodes for p in n.get("properties", {}).values() if "anyOf" in p)
    assert unions <= 16
    optional = sum(len(set(n.get("properties", {})) - set(n.get("required", []))) for n in objects)
    assert optional == 0


def jpeg_b64() -> str:
    buf = io.BytesIO()
    Image.new("RGB", (4, 4)).save(buf, "JPEG")
    return base64.b64encode(buf.getvalue()).decode()


def test_converts_messages_with_system_and_images() -> None:
    system, messages = to_claude_messages(
        [
            {"role": "system", "content": "rules"},
            {"role": "user", "content": "what is open?", "images": [jpeg_b64()]},
            {"role": "assistant", "content": "an editor"},
        ]
    )
    assert system == "rules"
    image, text = messages[0]["content"]
    assert image["source"]["media_type"] == "image/jpeg" and text == {
        "type": "text",
        "text": "what is open?",
    }
    assert messages[1] == {"role": "assistant", "content": [{"type": "text", "text": "an editor"}]}


# --- the real SDK against a fake Messages API ---------------------------------------------------


def sse(events: list[tuple[str, dict[str, Any]]]) -> bytes:
    return "".join(f"event: {name}\ndata: {json.dumps(data)}\n\n" for name, data in events).encode()


def stream_body(text: str, stop_reason: str = "end_turn") -> bytes:
    usage = {"input_tokens": 10, "output_tokens": 5}
    return sse(
        [
            ("message_start", {"type": "message_start", "message": {
                "id": "msg_1", "type": "message", "role": "assistant", "model": "claude-opus-5-5",
                "content": [], "stop_reason": None, "stop_sequence": None, "usage": usage}}),
            ("content_block_start", {"type": "content_block_start", "index": 0,
                                     "content_block": {"type": "text", "text": ""}}),
            ("content_block_delta", {"type": "content_block_delta", "index": 0,
                                     "delta": {"type": "text_delta", "text": text[:5]}}),
            ("content_block_delta", {"type": "content_block_delta", "index": 0,
                                     "delta": {"type": "text_delta", "text": text[5:]}}),
            ("content_block_stop", {"type": "content_block_stop", "index": 0}),
            ("message_delta", {"type": "message_delta",
                               "delta": {"stop_reason": stop_reason, "stop_sequence": None},
                               "usage": {"output_tokens": 5}}),
            ("message_stop", {"type": "message_stop"}),
        ]
    )  # fmt: skip


class FakeAnthropic:
    def __init__(self) -> None:
        self.requests: list[dict[str, Any]] = []
        self.status = 200
        self.reply = '{"answer": "A code editor.", "observations": []}'
        self.stop_reason = "end_turn"

    def handler(self, request: httpx2.Request) -> httpx2.Response:
        if request.url.path.startswith("/v1/models/"):
            return httpx2.Response(200, json={
                "id": "claude-opus-5-5", "type": "model", "display_name": "Claude Opus 5.5",
                "created_at": "2026-01-01T00:00:00Z", "max_input_tokens": 1000000,
                "max_tokens": 128000, "capabilities": None})  # fmt: skip
        self.requests.append(json.loads(request.content))
        if self.status != 200:
            return httpx2.Response(
                self.status,
                json={
                    "type": "error",
                    "error": {"type": "authentication_error", "message": "bad key"},
                },
            )
        return httpx2.Response(
            200,
            content=stream_body(self.reply, self.stop_reason),
            headers={"content-type": "text/event-stream"},
        )

    def provider(self) -> ClaudeProvider:
        client = anthropic.AsyncAnthropic(
            api_key="test-key",
            max_retries=0,
            http_client=anthropic.DefaultAsyncHttpxClient(
                transport=httpx2.MockTransport(self.handler)
            ),
        )
        return ClaudeProvider("claude-opus-5-5", client)


async def test_streams_structured_reply_with_image_and_schema() -> None:
    fake = FakeAnthropic()
    provider = fake.provider()
    schema = VisionResult.model_json_schema()
    text = "".join(
        [
            t
            async for t in provider.chat_stream(
                "claude-opus-5-5",
                [
                    {"role": "system", "content": "rules"},
                    {"role": "user", "content": "q", "images": [jpeg_b64()]},
                ],
                schema,
            )
        ]
    )
    assert json.loads(text)["answer"] == "A code editor."
    body = fake.requests[0]
    assert body["model"] == "claude-opus-5-5" and body["system"] == "rules"
    assert body["output_config"]["format"]["type"] == "json_schema"
    assert body["messages"][0]["content"][0]["type"] == "image"
    assert "thinking" not in body and "temperature" not in body  # Opus 5.5: adaptive, defaults
    await provider.aclose()


async def test_errors_become_clear_model_errors() -> None:
    fake = FakeAnthropic()
    fake.status = 401
    provider = fake.provider()
    with pytest.raises(ModelError, match="ant auth login"):
        [
            t
            async for t in provider.chat_stream(
                "claude-opus-5-5", [{"role": "user", "content": "q"}]
            )
        ]
    fake.status, fake.stop_reason = 200, "refusal"
    with pytest.raises(ModelError, match="declined"):
        [
            t
            async for t in provider.chat_stream(
                "claude-opus-5-5", [{"role": "user", "content": "q"}]
            )
        ]
    await provider.aclose()


async def test_lists_cloud_model_with_details_and_router_merges() -> None:
    fake = FakeAnthropic()
    cloud = fake.provider()
    info = (await cloud.list_models())[0]
    assert (info.name, info.cloud, info.context_length) == ("claude-opus-5-5", True, 1000000)

    class Down:
        async def list_models(self) -> list[ModelInfo]:
            raise ModelError("Ollama is not reachable")

    router = ModelRouter(Down(), [cloud])
    assert [m.name for m in await router.list_models()] == ["claude-opus-5-5"]
    assert router.is_cloud("claude-opus-5-5") and not router.is_cloud("qwen2.5vl:3b")
    await cloud.aclose()


# --- consent: screenshots never go to the cloud without it ------------------------------------


class CloudScripted(ScriptedModel):
    def is_cloud(self, model: str | None) -> bool:
        return model == "claude-opus-5-5"


def test_cloud_model_needs_consent_for_questions_and_tasks() -> None:
    model = CloudScripted(['{"answer": "ok", "observations": []}'])
    settings = Settings(auth_token=TOKEN, vision_model="claude-opus-5-5", _env_file=None)
    with TestClient(create_app(settings, model)) as c, connect_authenticated(c) as ws:
        grant(ws)
        ws.send_json(msg("vision.ask", {"question": "what is open?"}, "q1"))
        err = until(ws, lambda m: m["type"] == "error")["payload"]
        assert err["code"] == "permission_denied" and "cloud" in err["message"]
        ws.send_json(msg("task.start", {"instruction": "x", "max_steps": 2}, "t1"))
        assert "cloud" in until(ws, lambda m: m["type"] == "error")["payload"]["message"]
        assert model.calls == []  # nothing was sent anywhere

        ws.send_json(msg("permission.set", {"cloud": True}))
        assert until(ws, lambda m: m["type"] == "permission.state")["payload"]["cloud"] is True
        ws.send_json(msg("vision.ask", {"question": "what is open?"}, "q2"))
        assert until(ws, lambda m: m["type"] == "vision.answer")["payload"]["answer"] == "ok"
        assert model.calls and model.calls[0][-1]["images"]  # the screenshot went only now


async def test_without_credentials_the_model_is_listed_and_explains_sign_in(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for var in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_PROFILE"):
        monkeypatch.delenv(var, raising=False)
    fake = FakeAnthropic()
    client = anthropic.AsyncAnthropic(
        max_retries=0,
        http_client=anthropic.DefaultAsyncHttpxClient(transport=httpx2.MockTransport(fake.handler)),
    )
    provider = ClaudeProvider("claude-opus-5-5", client)
    if client.api_key or client.auth_token:
        pytest.skip("this machine has Claude credentials configured")
    info = (await provider.list_models())[0]  # must not raise: local models stay usable
    assert info.cloud and info.vision is None
    with pytest.raises(ModelError, match="ant auth login"):
        [
            t
            async for t in provider.chat_stream(
                "claude-opus-5-5", [{"role": "user", "content": "q"}]
            )
        ]
    assert fake.requests == []  # nothing was sent without credentials
