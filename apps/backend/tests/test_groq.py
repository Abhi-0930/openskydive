import json
from typing import Any

import httpx2
import pytest

from app.agent.models import AgentDecision
from app.models.base import ModelError
from app.models.claude import ModelRouter
from app.models.groq import GroqProvider
from tests.test_cloud import jpeg_b64, walk

MODEL = "qwen/qwen3.8-27b"


class FakeGroq:
    def __init__(self) -> None:
        self.requests: list[httpx2.Request] = []
        self.status = 200
        self.headers: dict[str, str] = {}
        self.limited = 0  # answer this many requests with 429 first

    def handler(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        if self.limited:
            self.limited -= 1
            limit = {"error": {"message": "TPM"}}
            return httpx2.Response(429, json=limit, headers={"retry-after": "3"})
        if self.status != 200:
            return httpx2.Response(
                self.status, json={"error": {"message": "nope"}}, headers=self.headers
            )
        if request.url.path.endswith("/models"):
            return httpx2.Response(200, json={"object": "list", "data": [
                {"id": MODEL, "object": "model", "context_window": 131072}]})  # fmt: skip
        body = json.loads(request.content)
        if body.get("stream"):
            chunks = [{"choices": [{"delta": {"content": t}}]} for t in ("A code ", "editor.")]
            sse = "".join(f"data: {json.dumps(c)}\n\n" for c in chunks) + "data: [DONE]\n\n"
            return httpx2.Response(200, content=sse.encode())
        content = json.dumps({"answer": "ok", "observations": []})
        return httpx2.Response(200, json={"choices": [{"message": {"content": content}}]})

    def provider(self) -> GroqProvider:
        return GroqProvider(MODEL, transport=httpx2.MockTransport(self.handler))


@pytest.fixture
def key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GROQ_API_KEY", "test-key-not-real")


async def test_without_a_key_it_is_listed_and_explains(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    fake = FakeGroq()
    provider = fake.provider()
    info = (await provider.list_models())[0]
    assert (info.name, info.cloud, info.provider) == (MODEL, True, "Groq")
    with pytest.raises(ModelError, match="GROQ_API_KEY"):
        [t async for t in provider.chat_stream(MODEL, [{"role": "user", "content": "q"}])]
    assert fake.requests == []  # nothing sent without a key
    await provider.aclose()


async def test_structured_decision_request(key: None) -> None:
    fake = FakeGroq()
    provider = fake.provider()
    assert (await provider.list_models())[0].context_length == 131072
    schema = AgentDecision.model_json_schema(mode="serialization")
    messages: list[dict[str, Any]] = [
        {"role": "system", "content": "rules"},
        {"role": "user", "content": "what next?", "images": [jpeg_b64()]},
    ]
    reply = "".join([t async for t in provider.chat_stream(MODEL, messages, schema)])
    assert json.loads(reply)["answer"] == "ok"
    request = fake.requests[-1]
    assert request.headers["authorization"] == "Bearer test-key-not-real"
    body = json.loads(request.content)
    assert "stream" not in body  # Groq cannot stream structured outputs
    fmt = body["response_format"]
    assert fmt["type"] == "json_schema" and fmt["json_schema"]["strict"] is True
    assert not any("oneOf" in n for n in walk(fmt["json_schema"]["schema"]))
    assert body["messages"][0] == {"role": "system", "content": "rules"}
    text, image = body["messages"][1]["content"]
    assert text == {"type": "text", "text": "what next?"}
    assert image["image_url"]["url"].startswith("data:image/jpeg;base64,")
    await provider.aclose()


async def test_plain_answers_stream(key: None) -> None:
    provider = FakeGroq().provider()
    parts = [t async for t in provider.chat_stream(MODEL, [{"role": "user", "content": "q"}])]
    assert parts == ["A code ", "editor."]
    await provider.aclose()


@pytest.mark.parametrize(
    ("status", "headers", "match"),
    [(401, {}, "rejected the API key"), (429, {"retry-after": "60"}, "nope Try again in 60 s")],
)
async def test_errors_are_explained(
    key: None, status: int, headers: dict[str, str], match: str
) -> None:
    fake = FakeGroq()
    fake.status, fake.headers = status, headers
    provider = fake.provider()
    with pytest.raises(ModelError, match=match):
        [t async for t in provider.chat_stream(MODEL, [{"role": "user", "content": "q"}])]
    await provider.aclose()


async def test_router_sends_the_groq_model_to_groq(key: None) -> None:
    class Local:
        async def list_models(self) -> list[Any]:
            return []

        def chat_stream(self, *a: Any, **k: Any) -> Any:
            raise AssertionError("must not use the local model")

    provider = FakeGroq().provider()
    router = ModelRouter(Local(), [provider])
    assert router.is_cloud(MODEL) and not router.is_cloud("qwen2.5vl:3b")
    # Groq gets smaller desktop screenshots (token limits); other models keep the setting.
    assert router.image_width_for(MODEL) == 768
    assert router.image_width_for("qwen2.5vl:3b") is None and router.image_width_for(None) is None
    assert "".join([t async for t in router.chat_stream(MODEL, [{"role": "user", "content": "q"}])])
    await provider.aclose()


@pytest.mark.parametrize("schema", [None, {"type": "object", "properties": {}}])
async def test_short_rate_limits_wait_and_retry(
    key: None, monkeypatch: pytest.MonkeyPatch, schema: dict[str, Any] | None
) -> None:
    waits: list[float] = []

    async def no_sleep(s: float) -> None:
        waits.append(s)

    monkeypatch.setattr("app.models.groq.asyncio.sleep", no_sleep)
    fake = FakeGroq()
    fake.limited = 2
    provider = fake.provider()
    out = [t async for t in provider.chat_stream(MODEL, [{"role": "user", "content": "q"}], schema)]
    assert out and waits == [3.0, 3.0] and len(fake.requests) == 3
    await provider.aclose()
