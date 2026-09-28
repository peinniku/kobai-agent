"""DeepSeek（OpenAI 互換の chat/completions）。SDK は使わず httpx で呼ぶ。

- 文章：stream=True で流す（申請書の起草）。
- JSON：response_format=json_object。型は指示文に JSON Schema を書いて渡す（Gemini のような型の強制はない）。
- 画像：data URL で渡す。対応していないモデルならエラーになる（黙って無視しない）。
- 考える過程（thinking）は既定で切る。Flash-Lite と同じ条件で比べるため。
"""

from __future__ import annotations

import base64
import contextlib
import json
import time
from collections.abc import AsyncIterator
from typing import Any

import httpx

from app.llm.types import (
    ImagePart,
    LLMError,
    LLMRequest,
    LLMResponse,
    LLMRetryable,
    TextPart,
    Usage,
)

BASE_URL = "https://api.deepseek.com"
RETRYABLE = {408, 429, 500, 502, 503, 504}


class DeepSeekProvider:
    name = "deepseek"

    def __init__(self, api_key: str, timeout_s: float, thinking: bool = False) -> None:
        self._headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
        self._timeout = httpx.Timeout(timeout_s, connect=10.0)
        self._thinking = thinking

    def _payload(self, req: LLMRequest, *, stream: bool) -> dict[str, Any]:
        content: list[dict[str, Any]] = []
        for p in req.parts:
            if isinstance(p, TextPart):
                content.append({"type": "text", "text": p.text})
            elif isinstance(p, ImagePart):
                url = f"data:{p.mime_type};base64,{base64.b64encode(p.data).decode()}"
                content.append({"type": "image_url", "image_url": {"url": url}})
        system = req.system
        if req.schema is not None:
            system += (
                "\n\n## 出力\n次の JSON Schema に合う JSON オブジェクトだけを出力する（説明文を付けない）。\n"
                + json.dumps(req.schema, ensure_ascii=False)
            )
        # 文字だけなら content は文字列で渡す（画像なしのモデルでも通るように）
        user: Any = (
            "\n".join(c["text"] for c in content)
            if all(c["type"] == "text" for c in content)
            else content
        )
        payload: dict[str, Any] = {
            "model": req.model,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "temperature": req.temperature,
            "max_tokens": req.max_output_tokens,
            "stream": stream,
            "thinking": {"type": "enabled" if self._thinking else "disabled"},
        }
        if stream:
            payload["stream_options"] = {"include_usage": True}
        if req.schema is not None:
            payload["response_format"] = {"type": "json_object"}
        return payload

    @staticmethod
    def _raise(status: int, body: str) -> None:
        msg = body[:200]
        with contextlib.suppress(ValueError, AttributeError):
            msg = json.loads(body).get("error", {}).get("message", msg)
        if status in RETRYABLE:
            raise LLMRetryable(f"DeepSeek {status}: {msg}")
        raise LLMError(f"DeepSeek {status}: {msg}")

    async def stream(self, req: LLMRequest) -> AsyncIterator[str | LLMResponse]:
        """文章を流す。最後に全文と利用量を 1 つ返す。"""
        t0 = time.perf_counter()
        text: list[str] = []
        usage = Usage()
        version = None
        try:
            async with (
                httpx.AsyncClient(timeout=self._timeout) as client,
                client.stream(
                    "POST", f"{BASE_URL}/chat/completions", headers=self._headers,
                    json=self._payload(req, stream=True),
                ) as r,
            ):  # fmt: skip
                if r.status_code >= 400:
                    self._raise(r.status_code, (await r.aread()).decode(errors="replace"))
                async for line in r.aiter_lines():
                    if not line.startswith("data: "):
                        continue
                    data = line[6:].strip()
                    if data == "[DONE]":
                        break
                    chunk = json.loads(data)
                    version = chunk.get("model", version)
                    if u := chunk.get("usage"):
                        usage = Usage(u.get("prompt_tokens", 0), u.get("completion_tokens", 0))
                    for choice in chunk.get("choices", []):
                        piece = (choice.get("delta") or {}).get("content")
                        if piece:
                            text.append(piece)
                            yield piece
        except httpx.TimeoutException as e:
            raise LLMRetryable("DeepSeek の応答が時間内に返りませんでした") from e
        except httpx.TransportError as e:
            raise LLMRetryable(f"DeepSeek に接続できませんでした（{e}）") from e
        yield LLMResponse(
            data={"text": "".join(text)}, provider=self.name, model=req.model, model_version=version,
            usage=usage, latency_ms=int((time.perf_counter() - t0) * 1000),
        )  # fmt: skip

    async def generate(self, req: LLMRequest) -> LLMResponse:
        if req.schema is None:
            final: LLMResponse | None = None
            async for x in self.stream(req):
                if isinstance(x, LLMResponse):
                    final = x
            assert final is not None
            return final
        t0 = time.perf_counter()
        try:
            async with httpx.AsyncClient(timeout=self._timeout) as client:
                r = await client.post(
                    f"{BASE_URL}/chat/completions", headers=self._headers,
                    json=self._payload(req, stream=False),
                )  # fmt: skip
        except httpx.TimeoutException as e:
            raise LLMRetryable("DeepSeek の応答が時間内に返りませんでした") from e
        except httpx.TransportError as e:
            raise LLMRetryable(f"DeepSeek に接続できませんでした（{e}）") from e
        if r.status_code >= 400:
            self._raise(r.status_code, r.text)
        body = r.json()
        raw = body["choices"][0]["message"].get("content") or ""
        try:
            data = json.loads(raw)
        except json.JSONDecodeError as e:
            raise LLMError("DeepSeek の応答が JSON ではありません") from e
        if not isinstance(data, dict):
            raise LLMError("DeepSeek の応答がオブジェクトではありません")
        u = body.get("usage") or {}
        return LLMResponse(
            data=data, provider=self.name, model=req.model, model_version=body.get("model"),
            usage=Usage(u.get("prompt_tokens", 0), u.get("completion_tokens", 0)),
            latency_ms=int((time.perf_counter() - t0) * 1000),
        )  # fmt: skip
