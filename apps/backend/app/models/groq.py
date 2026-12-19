"""Optional cloud provider: Groq's OpenAI-compatible API (https://console.groq.com/docs).

Same rules as the Claude provider: used only when chosen AND the "cloud" permission is on. The
key is read from the GROQ_API_KEY environment variable at request time; it is never stored.
"""

import asyncio
import json
import logging
import os
from collections.abc import AsyncIterator
from typing import Any

import httpx2

from app.models.base import ModelError, ModelInfo
from app.models.claude import to_claude_schema

log = logging.getLogger(__name__)

BASE_URL = "https://api.groq.com/openai/v1"
MAX_RETRIES = 4  # waits on 429 before giving up
MAX_WAIT_S = 65.0  # one per-minute window; longer waits (daily limit) fail at once
DEFAULT_GROQ_MODEL = "qwen/qwen3.8-27b"  # listed by Groq as image-capable, with strict JSON schema
KEY_HINT = 'Create a key at console.groq.com and set it: setx GROQ_API_KEY "<key>", then restart.'


def to_openai_messages(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Ollama-style messages (role, content, images=[b64 jpeg]) -> OpenAI chat format."""
    out: list[dict[str, Any]] = []
    for m in messages:
        images = m.get("images") or []
        if not images:
            out.append({"role": m["role"], "content": m["content"]})
            continue
        parts: list[dict[str, Any]] = [{"type": "text", "text": m["content"]}]
        parts += [
            {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{img}"}}
            for img in images
        ]
        out.append({"role": m["role"], "content": parts})
    return out


class GroqProvider:
    name = "Groq"
    # Free plan: 7,000 input tokens/min. Smaller desktop screenshots fit about 3 steps a minute.
    image_width = 768

    def __init__(self, model: str, transport: httpx2.AsyncBaseTransport | None = None) -> None:
        self.model = model
        timeout = httpx2.Timeout(connect=5.0, read=120.0, write=30.0, pool=5.0)
        self._http = httpx2.AsyncClient(base_url=BASE_URL, timeout=timeout, transport=transport)

    def _headers(self) -> dict[str, str]:
        key = os.environ.get("GROQ_API_KEY", "").strip()
        if not key:
            raise ModelError(f"No Groq API key found. {KEY_HINT}")
        return {"Authorization": f"Bearer {key}"}

    async def list_models(self) -> list[ModelInfo]:
        """The configured model; the context size comes from Groq's model list when reachable."""
        context: int | None = None
        try:
            res = await self._http.get("/models", headers=self._headers())
            if res.status_code == 200:
                models: list[dict[str, Any]] = res.json().get("data", [])
                entry = next((m for m in models if m.get("id") == self.model), {})
                context = entry.get("context_window")
        except (ModelError, httpx2.HTTPError, ValueError):
            pass  # no key or offline: still offered; using it explains what to do
        # Groq's model list does not report image support; its docs list this model as vision.
        return [ModelInfo(self.model, 0, None, None, context, cloud=True, provider=self.name)]

    async def load(self, model: str) -> None:
        pass

    async def chat_stream(
        self,
        model: str,
        messages: list[dict[str, Any]],
        json_schema: dict[str, Any] | None = None,
    ) -> AsyncIterator[str]:
        body: dict[str, Any] = {"model": model, "messages": to_openai_messages(messages)}
        headers = self._headers()
        try:
            if json_schema is not None:
                # Groq: structured outputs cannot be streamed, so this is one plain request.
                body["response_format"] = {
                    "type": "json_schema",
                    "json_schema": {
                        "name": "decision",
                        "strict": True,  # needs all fields required + additionalProperties false
                        "schema": to_claude_schema(json_schema),
                    },
                }
                for attempt in range(MAX_RETRIES + 1):
                    res = await self._http.post("/chat/completions", json=body, headers=headers)
                    if not await self._wait_if_limited(res.status_code, res.headers, attempt):
                        break
                self._raise_for(res.status_code, res.content, res.headers.get("retry-after"))
                yield res.json()["choices"][0]["message"].get("content") or ""
                return
            body["stream"] = True
            for attempt in range(MAX_RETRIES + 1):
                async with self._http.stream(
                    "POST", "/chat/completions", json=body, headers=headers
                ) as res:
                    if await self._wait_if_limited(res.status_code, res.headers, attempt):
                        continue
                    if res.status_code != 200:
                        self._raise_for(
                            res.status_code, await res.aread(), res.headers.get("retry-after")
                        )
                    async for line in res.aiter_lines():
                        if not line.startswith("data:"):
                            continue
                        data = line[5:].strip()
                        if data == "[DONE]":
                            return
                        delta = json.loads(data)["choices"][0].get("delta", {})
                        if text := delta.get("content"):
                            yield text
                    return
        except httpx2.HTTPError as e:
            raise ModelError(f"Could not reach Groq: {e}") from e

    @staticmethod
    async def _wait_if_limited(status: int, headers: httpx2.Headers, attempt: int) -> bool:
        """On a short rate limit (the free plan's tokens per minute), wait as told and retry."""
        if status != 429 or attempt >= MAX_RETRIES:
            return False
        try:
            wait = float(headers.get("retry-after", "2"))
        except ValueError:
            wait = 2.0
        if wait > MAX_WAIT_S:
            return False  # e.g. the daily limit: fail now with Groq's message instead of hanging
        log.info("Groq rate limit; retrying in %.0f s (attempt %d)", wait, attempt + 1)
        await asyncio.sleep(max(wait, 1.0))
        return True

    @staticmethod
    def _raise_for(status: int, content: bytes, retry_after: str | None) -> None:
        if status == 200:
            return
        try:
            message = str(json.loads(content)["error"]["message"])
        except (ValueError, KeyError, TypeError):
            message = f"HTTP {status}"
        if status == 401:
            raise ModelError(f"Groq rejected the API key. {KEY_HINT}")
        if status == 429:
            wait = f" Try again in {retry_after} s." if retry_after else ""
            raise ModelError(f"Groq rate limit reached: {message}{wait}")
        raise ModelError(f"Groq error: {message}")

    async def aclose(self) -> None:
        await self._http.aclose()
