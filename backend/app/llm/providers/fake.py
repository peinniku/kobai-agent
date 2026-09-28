"""テスト用：決まった応答を返す。呼ばれた要求は calls に残る。"""

from __future__ import annotations

from collections.abc import AsyncIterator, Callable
from typing import Any

from app.llm.types import LLMRequest, LLMResponse, Usage, chunks


class FakeProvider:
    name = "fake"

    def __init__(
        self, respond: Callable[[LLMRequest], dict[str, Any] | Exception], *, tokens: int = 100
    ) -> None:
        self.respond = respond
        self.tokens = tokens
        self.calls: list[LLMRequest] = []

    async def generate(self, req: LLMRequest) -> LLMResponse:
        self.calls.append(req)
        out = self.respond(req)
        if isinstance(out, Exception):
            raise out
        return LLMResponse(
            data=out,
            provider=self.name,
            model=req.model,
            model_version=f"{req.model}-fake",
            usage=Usage(self.tokens, self.tokens // 2),
            latency_ms=1,
            source="fake",
        )

    async def stream(self, req: LLMRequest) -> AsyncIterator[str | LLMResponse]:
        resp = await self.generate(req)
        for c in chunks(str(resp.data.get("text", ""))):
            yield c
        yield resp
