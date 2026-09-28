"""Claude（anthropic SDK）。比較用。返す JSON の型は、1 つだけの道具の入力として強制する。"""

from __future__ import annotations

import base64
import time
from collections.abc import AsyncIterator
from typing import Any

import anthropic

from app.llm.types import LLMError, LLMRequest, LLMResponse, LLMRetryable, TextPart, Usage

TOOL = "record_result"


class AnthropicProvider:
    name = "anthropic"

    def __init__(self, api_key: str, timeout_s: float) -> None:
        self._client = anthropic.AsyncAnthropic(api_key=api_key, timeout=timeout_s, max_retries=0)

    async def stream(self, req: LLMRequest) -> AsyncIterator[str | LLMResponse]:
        t0 = time.perf_counter()
        try:
            async with self._client.messages.stream(
                model=req.model,
                system=req.system,
                max_tokens=req.max_output_tokens,
                messages=[{"role": "user", "content": self._content(req)}],  # type: ignore[list-item]
            ) as s:
                async for text in s.text_stream:
                    yield text
                final = await s.get_final_message()
        except (
            anthropic.RateLimitError,
            anthropic.APITimeoutError,
            anthropic.APIConnectionError,
        ) as e:
            raise LLMRetryable(f"Claude: {e}") from e
        except anthropic.APIStatusError as e:
            if e.status_code >= 500:
                raise LLMRetryable(f"Claude {e.status_code}") from e
            raise LLMError(f"Claude {e.status_code}: {e.message}") from e
        text = "".join(b.text for b in final.content if b.type == "text")
        yield LLMResponse(
            data={"text": text}, provider=self.name, model=req.model, model_version=final.model,
            usage=Usage(final.usage.input_tokens, final.usage.output_tokens),
            latency_ms=int((time.perf_counter() - t0) * 1000),
        )  # fmt: skip

    def _content(self, req: LLMRequest) -> list[dict[str, Any]]:
        content: list[dict[str, Any]] = []
        for p in req.parts:
            if isinstance(p, TextPart):
                content.append({"type": "text", "text": p.text})
            else:
                content.append(
                    {
                        "type": "image",
                        "source": {
                            "type": "base64",
                            "media_type": p.mime_type,
                            "data": base64.b64encode(p.data).decode(),
                        },
                    }
                )
        return content

    async def generate(self, req: LLMRequest) -> LLMResponse:
        if req.schema is None:
            final: LLMResponse | None = None
            async for x in self.stream(req):
                if isinstance(x, LLMResponse):
                    final = x
            assert final is not None
            return final
        content: list[dict[str, Any]] = []
        for p in req.parts:
            if isinstance(p, TextPart):
                content.append({"type": "text", "text": p.text})
            else:
                content.append(
                    {
                        "type": "image",
                        "source": {
                            "type": "base64",
                            "media_type": p.mime_type,
                            "data": base64.b64encode(p.data).decode(),
                        },
                    }
                )
        t0 = time.perf_counter()
        try:
            resp = await self._client.messages.create(
                model=req.model,
                system=req.system,
                max_tokens=req.max_output_tokens,
                temperature=req.temperature,
                messages=[{"role": "user", "content": content}],  # type: ignore[list-item]
                tools=[
                    {
                        "name": TOOL,
                        "description": "読み取った結果を記録する",
                        "input_schema": req.schema,
                    }
                ],
                tool_choice={"type": "tool", "name": TOOL},
            )
        except (
            anthropic.RateLimitError,
            anthropic.APITimeoutError,
            anthropic.APIConnectionError,
        ) as e:
            raise LLMRetryable(f"Claude: {e}") from e
        except anthropic.APIStatusError as e:
            if e.status_code >= 500:
                raise LLMRetryable(f"Claude {e.status_code}") from e
            raise LLMError(f"Claude {e.status_code}: {e.message}") from e
        latency = int((time.perf_counter() - t0) * 1000)

        block = next((b for b in resp.content if b.type == "tool_use"), None)
        if block is None or not isinstance(block.input, dict):
            raise LLMError("Claude が結果を返しませんでした")
        return LLMResponse(
            data=dict(block.input),  # type: ignore[arg-type]
            provider=self.name,
            model=req.model,
            model_version=resp.model,
            usage=Usage(resp.usage.input_tokens, resp.usage.output_tokens),
            latency_ms=latency,
        )
