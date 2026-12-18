"""Ollama adapter over its HTTP API (https://github.com/ollama/ollama/blob/main/docs/api.md)."""

import asyncio
import json
from collections.abc import AsyncIterator
from typing import Any

import httpx2

from app.models.base import ModelError, ModelInfo

MAX_OUTPUT_TOKENS = 1024  # an agent decision is ~200-400 tokens, a vision answer less
# Ollama unloads after 5 min idle by default; reloading costs seconds to minutes on CPU. Keep the
# selected model for a working session; Ollama still frees it after this much idle time.
KEEP_ALIVE = "30m"


class OllamaProvider:
    def __init__(self, base_url: str, transport: httpx2.AsyncBaseTransport | None = None) -> None:
        # Generation on CPU can take minutes; only connecting should fail fast.
        timeout = httpx2.Timeout(connect=3.0, read=300.0, write=30.0, pool=5.0)
        self._http = httpx2.AsyncClient(base_url=base_url, timeout=timeout, transport=transport)
        self._thinking: dict[str, bool] = {}  # model -> reports the "thinking" capability

    async def aclose(self) -> None:
        await self._http.aclose()

    async def list_models(self) -> list[ModelInfo]:
        tags = await self._get_json("GET", "/api/tags")
        models = tags.get("models", [])
        shows = await asyncio.gather(
            *(self._get_json("POST", "/api/show", {"model": m["name"]}) for m in models)
        )
        for m, show in zip(models, shows, strict=True):
            self._thinking[m["name"]] = "thinking" in (show.get("capabilities") or [])
        return [_model_info(m, show) for m, show in zip(models, shows, strict=True)]

    async def load(self, model: str) -> None:
        # A generate request with no prompt just loads the model into memory.
        await self._get_json("POST", "/api/generate", {"model": model, "keep_alive": KEEP_ALIVE})

    async def _is_thinking(self, model: str) -> bool:
        if model not in self._thinking:
            show = await self._get_json("POST", "/api/show", {"model": model})
            self._thinking[model] = "thinking" in (show.get("capabilities") or [])
        return self._thinking[model]

    async def chat_stream(
        self,
        model: str,
        messages: list[dict[str, Any]],
        json_schema: dict[str, Any] | None = None,
    ) -> AsyncIterator[str]:
        # Cap output: small models sometimes loop until the context fills (seen: 26 minutes).
        body: dict[str, Any] = {
            "model": model,
            "messages": messages,
            "stream": True,
            "options": {"num_predict": MAX_OUTPUT_TOKENS},
            "keep_alive": KEEP_ALIVE,
        }
        if json_schema is not None:
            body["format"] = json_schema  # Ollama constrains decoding to this schema
        if await self._is_thinking(model):
            # Hidden reasoning spends the output budget (and minutes on CPU) before any answer.
            body["think"] = False
        try:
            async with self._http.stream("POST", "/api/chat", json=body) as res:
                if res.status_code != 200:
                    raise ModelError(_error_text(await res.aread(), res.status_code))
                answered, reasoned = False, False
                async for line in res.aiter_lines():
                    if not line:
                        continue
                    chunk = json.loads(line)
                    if "error" in chunk:
                        raise ModelError(str(chunk["error"]))
                    message = chunk.get("message", {})
                    reasoned = reasoned or bool(message.get("thinking"))
                    if text := message.get("content"):
                        answered = True
                        yield text
                    if chunk.get("done"):
                        if reasoned and not answered:
                            # Seen with qwen3-vl:4b: think=false is ignored and the whole reply
                            # goes to hidden reasoning, leaving no answer.
                            raise ModelError(
                                f"{model} only produced hidden reasoning and no answer; "
                                "choose a non-thinking vision model such as qwen2.5vl:3b"
                            )
                        return
        except httpx2.HTTPError as e:
            raise ModelError(f"Ollama request failed: {e}") from e

    async def _get_json(
        self, method: str, path: str, body: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        try:
            res = await self._http.request(method, path, json=body)
        except httpx2.HTTPError as e:
            raise ModelError(f"Ollama is not reachable at {self._http.base_url}: {e}") from e
        if res.status_code != 200:
            raise ModelError(_error_text(res.content, res.status_code))
        data: dict[str, Any] = res.json()
        return data


def _error_text(content: bytes, status: int) -> str:
    try:
        return str(json.loads(content)["error"])
    except (ValueError, KeyError, TypeError):
        return f"Ollama returned HTTP {status}"


def _model_info(tag: dict[str, Any], show: dict[str, Any]) -> ModelInfo:
    caps = show.get("capabilities")  # absent on old Ollama versions: report unknown, not "no"
    model_info = show.get("model_info", {})
    context = next(
        (v for k, v in model_info.items() if k.endswith(".context_length") and isinstance(v, int)),
        None,
    )
    return ModelInfo(
        name=tag["name"],
        size_bytes=int(tag.get("size", 0)),
        vision=None if caps is None else "vision" in caps,
        tools=None if caps is None else "tools" in caps,
        context_length=context,
    )
