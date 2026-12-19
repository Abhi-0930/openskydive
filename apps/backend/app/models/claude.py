"""Optional cloud provider: Claude through the official Anthropic SDK.

Screenshots leave the computer only when the user has selected this model AND turned on the
"cloud" permission (checked by the callers). Credentials are resolved by the SDK itself:
ANTHROPIC_API_KEY or an `ant auth login` profile; this module never stores a key.
"""

import base64
import copy
import logging
from collections.abc import AsyncIterator
from typing import Any

import anthropic

from app.models.base import ModelError, ModelInfo

log = logging.getLogger(__name__)

DEFAULT_CLOUD_MODEL = "claude-opus-5-5"
MAX_TOKENS = 16_000  # thinking counts toward this; the JSON reply itself is small
SIGN_IN_HINT = (
    "Sign in for Claude: install Anthropic's `ant` CLI and run `ant auth login`, "
    "or set the ANTHROPIC_API_KEY environment variable, then restart OpenSkydive."
)
# Structured outputs reject these JSON Schema keywords; Pydantic still validates them locally.
_UNSUPPORTED = {
    "minimum", "maximum", "exclusiveMinimum", "exclusiveMaximum", "multipleOf",
    "minLength", "maxLength", "maxItems", "discriminator",
}  # fmt: skip


def to_claude_schema(schema: dict[str, Any]) -> dict[str, Any]:
    """Pydantic JSON Schema -> the subset structured outputs accept (oneOf -> anyOf, no limits)."""

    def clean(node: Any) -> Any:
        if isinstance(node, list):
            return [clean(n) for n in node]
        if not isinstance(node, dict):
            return node
        out: dict[str, Any] = {}
        for key, value in node.items():
            if key in _UNSUPPORTED or (key == "minItems" and value not in (0, 1)):
                continue
            out["anyOf" if key == "oneOf" else key] = clean(value)
        if out.get("type") == "object":
            out["additionalProperties"] = False
        return out

    result: dict[str, Any] = clean(copy.deepcopy(schema))
    return result


def to_claude_messages(messages: list[dict[str, Any]]) -> tuple[str, list[dict[str, Any]]]:
    """Ollama-style messages (role, content, images=[b64 jpeg]) -> (system, Claude messages)."""
    system_parts: list[str] = []
    out: list[dict[str, Any]] = []
    for m in messages:
        if m["role"] == "system":
            system_parts.append(m["content"])
            continue
        blocks: list[dict[str, Any]] = [
            {
                "type": "image",
                "source": {"type": "base64", "media_type": _media_type(img), "data": img},
            }
            for img in m.get("images", [])
        ]
        blocks.append({"type": "text", "text": m["content"] or "(empty)"})
        out.append({"role": m["role"], "content": blocks})
    return "\n\n".join(system_parts), out


def _media_type(b64: str) -> str:
    head = base64.b64decode(b64[:16] + "=" * (-len(b64[:16]) % 4))
    return "image/png" if head.startswith(b"\x89PNG") else "image/jpeg"


class ClaudeProvider:
    def __init__(self, model: str, client: anthropic.AsyncAnthropic | None = None) -> None:
        self.model = model
        self._client = client

    @property
    def client(self) -> anthropic.AsyncAnthropic:
        if self._client is None:
            self._client = anthropic.AsyncAnthropic()  # credentials: env var or `ant` profile
        return self._client

    async def list_models(self) -> list[ModelInfo]:
        """The configured Claude model; capabilities come from the Models API when reachable."""
        vision: bool | None = None
        context: int | None = None
        try:
            info = await self.client.models.retrieve(self.model)
            if info.capabilities is not None:  # SDK 2.x: typed CapabilitySupport leaves
                vision = info.capabilities.image_input.supported
            context = info.max_input_tokens
        except (anthropic.APIError, TypeError) as e:
            # Not signed in (the SDK raises TypeError when it finds no credentials) or offline:
            # still offer the model; using it explains how to sign in.
            log.info("Could not read Claude model details (%s)", type(e).__name__)
        return [ModelInfo(self.model, 0, vision, True, context, cloud=True, provider="Anthropic")]

    async def load(self, model: str) -> None:
        pass  # nothing to load: the model runs at Anthropic

    async def chat_stream(
        self,
        model: str,
        messages: list[dict[str, Any]],
        json_schema: dict[str, Any] | None = None,
    ) -> AsyncIterator[str]:
        system, claude_messages = to_claude_messages(messages)
        kwargs: dict[str, Any] = {}
        if json_schema is not None:
            kwargs["output_config"] = {
                "format": {"type": "json_schema", "schema": to_claude_schema(json_schema)}
            }
        try:
            # Adaptive thinking is always on for this model; effort stays at its default.
            async with self.client.messages.stream(
                model=model,
                max_tokens=MAX_TOKENS,
                system=system,
                messages=claude_messages,  # type: ignore[arg-type]
                **kwargs,
            ) as stream:
                async for text in stream.text_stream:
                    yield text
                final = await stream.get_final_message()
            if final.stop_reason == "refusal":
                raise ModelError("Claude declined this request")
            if final.stop_reason == "max_tokens":
                raise ModelError("Claude's reply was cut off (output limit reached)")
        except anthropic.AuthenticationError as e:
            raise ModelError(f"Claude rejected the credentials. {SIGN_IN_HINT}") from e
        except anthropic.PermissionDeniedError as e:
            raise ModelError(f"This Claude account may not use {model}: {e.message}") from e
        except anthropic.NotFoundError as e:
            raise ModelError(f"Claude model {model!r} was not found") from e
        except anthropic.RateLimitError as e:
            raise ModelError("Claude rate limit reached; try again shortly") from e
        except anthropic.BadRequestError as e:
            raise ModelError(f"Claude rejected the request: {e.message}") from e
        except anthropic.APIStatusError as e:
            raise ModelError(f"Claude API error ({e.status_code}): {e.message}") from e
        except anthropic.APIConnectionError as e:
            raise ModelError("Could not reach Claude; check the internet connection") from e
        except anthropic.AnthropicError as e:
            raise ModelError(f"Claude is not set up: {e}. {SIGN_IN_HINT}") from e
        except TypeError as e:  # the SDK's "Could not resolve authentication method"
            raise ModelError(f"No Claude credentials found. {SIGN_IN_HINT}") from e

    async def aclose(self) -> None:
        if self._client is not None:
            await self._client.close()


class ModelRouter:
    """Local models (Ollama) plus optional cloud models (Claude, Groq), behind one provider."""

    def __init__(self, local: Any, clouds: list[Any]) -> None:
        self.local, self.clouds = local, clouds

    def is_cloud(self, model: str | None) -> bool:
        return any(c.model == model for c in self.clouds)

    def image_width_for(self, model: str | None) -> int | None:
        """A provider's own screenshot width cap (e.g. Groq's token limits), else None."""
        return getattr(self._for(model), "image_width", None) if model else None

    def _for(self, model: str) -> Any:
        return next((c for c in self.clouds if c.model == model), self.local)

    async def list_models(self) -> list[ModelInfo]:
        cloud = [m for c in self.clouds for m in await c.list_models()]
        local: list[ModelInfo]
        try:
            local = await self.local.list_models()
        except ModelError:
            if not cloud:
                raise
            local = []  # Ollama absent: the cloud model is still usable
        return local + cloud

    async def load(self, model: str) -> None:
        await self._for(model).load(model)

    def chat_stream(
        self,
        model: str,
        messages: list[dict[str, Any]],
        json_schema: dict[str, Any] | None = None,
    ) -> AsyncIterator[str]:
        stream: AsyncIterator[str] = self._for(model).chat_stream(model, messages, json_schema)
        return stream

    async def aclose(self) -> None:
        for p in (self.local, *self.clouds):
            if hasattr(p, "aclose"):
                await p.aclose()
