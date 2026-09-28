"""Google Gemini（google-genai SDK）。返す JSON の型を JSON Schema で指定して呼ぶ。"""

from __future__ import annotations

import json
import time
from collections.abc import AsyncIterator

import httpx
from google import genai
from google.genai import errors, types

from app.llm.types import (
    ImagePart,
    LLMError,
    LLMRequest,
    LLMResponse,
    LLMRetryable,
    TextPart,
    Usage,
)

RETRYABLE = {408, 429, 500, 502, 503, 504}


class GeminiProvider:
    name = "gemini"

    def __init__(self, api_key: str, timeout_s: float) -> None:
        self._client = genai.Client(
            api_key=api_key, http_options=types.HttpOptions(timeout=int(timeout_s * 1000))
        )

    def _contents_and_config(
        self, req: LLMRequest
    ) -> tuple[types.Content, types.GenerateContentConfig]:
        parts = [
            types.Part.from_text(text=p.text)
            if isinstance(p, TextPart)
            else types.Part.from_bytes(data=p.data, mime_type=p.mime_type)
            for p in req.parts
            if isinstance(p, TextPart | ImagePart)
        ]
        json_mode = req.schema is not None
        config = types.GenerateContentConfig(
            system_instruction=req.system,
            temperature=req.temperature,
            max_output_tokens=req.max_output_tokens,
            response_mime_type="application/json" if json_mode else None,
            response_json_schema=req.schema if json_mode else None,
            # 道具（関数呼び出し）は使わない
            automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
        )
        return types.Content(role="user", parts=parts), config

    async def stream(self, req: LLMRequest) -> AsyncIterator[str | LLMResponse]:
        """文章を流す（申請書の起草など）。最後に全文と利用量を 1 つ返す。"""
        contents, config = self._contents_and_config(req)
        t0 = time.perf_counter()
        text, usage, version = [], Usage(), None
        try:
            async for chunk in await self._client.aio.models.generate_content_stream(
                model=req.model, contents=contents, config=config
            ):
                if chunk.text:
                    text.append(chunk.text)
                    yield chunk.text
                if um := chunk.usage_metadata:
                    usage = Usage(
                        um.prompt_token_count or 0,
                        (um.candidates_token_count or 0) + (um.thoughts_token_count or 0),
                    )
                version = chunk.model_version or version
        except errors.APIError as e:
            if e.code in RETRYABLE:
                raise LLMRetryable(f"Gemini {e.code}: {e.message}") from e
            raise LLMError(f"Gemini {e.code}: {e.message}") from e
        except httpx.TimeoutException as e:
            raise LLMRetryable("Gemini の応答が時間内に返りませんでした") from e
        yield LLMResponse(
            data={"text": "".join(text)}, provider=self.name, model=req.model,
            model_version=version, usage=usage, latency_ms=int((time.perf_counter() - t0) * 1000),
        )  # fmt: skip

    async def generate(self, req: LLMRequest) -> LLMResponse:
        if req.schema is None:
            final: LLMResponse | None = None
            async for x in self.stream(req):
                if isinstance(x, LLMResponse):
                    final = x
            assert final is not None
            return final
        parts = [
            types.Part.from_text(text=p.text)
            if isinstance(p, TextPart)
            else types.Part.from_bytes(data=p.data, mime_type=p.mime_type)
            for p in req.parts
            if isinstance(p, TextPart | ImagePart)
        ]
        config = types.GenerateContentConfig(
            system_instruction=req.system,
            temperature=req.temperature,
            max_output_tokens=req.max_output_tokens,
            response_mime_type="application/json",
            response_json_schema=req.schema,
            # 道具（関数呼び出し）は使わない
            automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
        )
        t0 = time.perf_counter()
        try:
            resp = await self._client.aio.models.generate_content(
                model=req.model, contents=[types.Content(role="user", parts=parts)], config=config
            )
        except errors.APIError as e:
            if e.code in RETRYABLE:
                raise LLMRetryable(f"Gemini {e.code}: {e.message}") from e
            raise LLMError(f"Gemini {e.code}: {e.message}") from e
        except httpx.TimeoutException as e:
            raise LLMRetryable("Gemini の応答が時間内に返りませんでした") from e
        latency = int((time.perf_counter() - t0) * 1000)

        text = resp.text or ""
        try:
            data = json.loads(text)
        except json.JSONDecodeError as e:
            raise LLMError("Gemini の応答が JSON ではありません") from e
        if not isinstance(data, dict):
            raise LLMError("Gemini の応答がオブジェクトではありません")
        um = resp.usage_metadata
        usage = Usage(
            input_tokens=(um.prompt_token_count or 0) if um else 0,
            # 考える過程のトークンも出力として課金される
            output_tokens=((um.candidates_token_count or 0) + (um.thoughts_token_count or 0))
            if um
            else 0,
        )
        return LLMResponse(
            data=data,
            provider=self.name,
            model=req.model,
            model_version=resp.model_version,
            usage=usage,
            latency_ms=latency,
        )
