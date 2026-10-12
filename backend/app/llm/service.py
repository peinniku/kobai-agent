"""LLM の窓口（docs/m3_ingest.md §6）。呼び出し側はこれだけを使う。

    svc = LLMService(settings, store)
    resp = await svc.generate(req)            # キャッシュ → 記録 → 実際の API の順に探す
    resp = await svc.generate(req, mode="live", record={...})  # 評価・記録用：必ず API を呼ぶ

- キャッシュ（llm_call）に同じ鍵があれば、そこから返す（費用 0）。
- 記録（domain/replays/）があれば、そこから返す（費用 0）。
- どちらもなければ、キーがあり 1 日の上限額の中でだけ実際の API を呼ぶ。
- 429・5xx・時間切れは、間隔を空けて 2 回まで再試行する。
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import replace
from datetime import datetime, time
from typing import Any, Literal, Protocol

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import TOKYO
from app.core.config import Settings
from app.llm.pricing import estimate_jpy
from app.llm.providers.replay import ReplayProvider, provider_for, replay_stream, write_replay
from app.llm.types import (
    LLMProvider,
    LLMRequest,
    LLMResponse,
    LLMRetryable,
    LLMUnavailable,
    ReplayMiss,
    Usage,
)
from app.models.llm import LlmCall

log = logging.getLogger(__name__)

Mode = Literal["auto", "live", "replay"]
BACKOFF_S = (2.0, 8.0)


class CallStore(Protocol):
    """呼び出しの記録とキャッシュの置き場所。"""

    async def get(self, key: str) -> LLMResponse | None: ...
    async def put(self, key: str, req: LLMRequest, resp: LLMResponse) -> None: ...
    async def spent_today_jpy(self) -> float: ...


class DbCallStore:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get(self, key: str) -> LLMResponse | None:
        row = await self.session.scalar(select(LlmCall).where(LlmCall.key == key))
        if row is None:
            return None
        return LLMResponse(
            data=row.response,
            provider=row.provider,
            model=row.model,
            model_version=row.model_version,
            usage=Usage(row.input_tokens, row.output_tokens),
            latency_ms=row.latency_ms,
            cost_jpy=0.0,
            source="cache",
        )

    async def put(self, key: str, req: LLMRequest, resp: LLMResponse) -> None:
        self.session.add(
            LlmCall(
                key=key,
                task=req.task,
                provider=resp.provider,
                model=resp.model,
                model_version=resp.model_version,
                prompt_version=req.prompt_version,
                input_tokens=resp.usage.input_tokens,
                output_tokens=resp.usage.output_tokens,
                latency_ms=resp.latency_ms,
                cost_jpy=resp.cost_jpy,
                response=resp.data,
            )
        )
        await self.session.flush()

    async def spent_today_jpy(self) -> float:
        start = datetime.combine(datetime.now(TOKYO).date(), time.min, TOKYO)
        total = await self.session.scalar(
            select(func.coalesce(func.sum(LlmCall.cost_jpy), 0)).where(LlmCall.created_at >= start)
        )
        return float(total or 0)


class MemoryCallStore:
    """テスト・評価用。"""

    def __init__(self) -> None:
        self.items: dict[str, LLMResponse] = {}
        self.spent = 0.0

    async def get(self, key: str) -> LLMResponse | None:
        hit = self.items.get(key)
        return replace(hit, cost_jpy=0.0, source="cache") if hit else None

    async def put(self, key: str, req: LLMRequest, resp: LLMResponse) -> None:
        self.items[key] = resp
        self.spent += resp.cost_jpy or 0.0

    async def spent_today_jpy(self) -> float:
        return self.spent


def live_provider(settings: Settings, model: str) -> LLMProvider | None:
    """実際に呼べるプロバイダ。キーがなければ None。"""
    if settings.llm_provider in ("replay", "fake"):
        return None
    if provider_for(model) == "anthropic":
        key = settings.anthropic_api_key
        if key is None:
            return None
        from app.llm.providers.anthropic import AnthropicProvider

        return AnthropicProvider(key.get_secret_value(), settings.llm_timeout_s)
    if provider_for(model) == "deepseek":
        key = settings.deepseek_api_key
        if key is None:
            return None
        from app.llm.providers.deepseek import DeepSeekProvider

        return DeepSeekProvider(key.get_secret_value(), settings.llm_timeout_s)
    key = settings.gemini_api_key
    if key is None:
        return None
    from app.llm.providers.gemini import GeminiProvider

    return GeminiProvider(key.get_secret_value(), settings.llm_timeout_s)


class LLMService:
    def __init__(
        self,
        settings: Settings,
        store: CallStore,
        *,
        live: Callable[[str], LLMProvider | None] | None = None,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self.settings = settings
        self.store = store
        self.replay = ReplayProvider(settings.replay_dir)
        self._live = live or (lambda model: live_provider(settings, model))
        self._sleep = sleep

    def can_call_live(self, model: str) -> bool:
        return self._live(model) is not None

    async def generate(
        self, req: LLMRequest, *, mode: Mode = "auto", record: dict[str, Any] | None = None
    ) -> LLMResponse:
        """record を渡すと、実際に呼んだ結果を domain/replays/ にも書く（値は人が読むための情報）。"""
        key = req.cache_key(provider_for(req.model))
        if mode != "live":
            if hit := await self.store.get(key):
                return hit
            try:
                return await self.replay.generate(req)
            except ReplayMiss:
                if mode == "replay":
                    raise
        return await self._call_live(key, req, record=record)

    async def _call_live(
        self, key: str, req: LLMRequest, *, record: dict[str, Any] | None
    ) -> LLMResponse:
        provider = self._live(req.model)
        if provider is None:
            raise LLMUnavailable("API キーが設定されていないため、記録済みの結果しか使えません")
        spent = await self.store.spent_today_jpy()
        if spent >= self.settings.llm_daily_budget_jpy:
            raise LLMUnavailable("今日の読み取りの上限額に達しました。明日また試してください")

        resp = await self._with_retries(provider, req)
        cost = estimate_jpy(resp.model, resp.usage, self.settings.usd_jpy)
        resp = replace(resp, cost_jpy=cost, source="live")
        await self.store.put(key, req, resp)
        if record is not None:
            write_replay(self.settings.replay_dir, req, resp, meta=record)
        log.info(
            "LLM %s %s in=%d out=%d %dms ¥%s",
            req.task,
            resp.model,
            resp.usage.input_tokens,
            resp.usage.output_tokens,
            resp.latency_ms,
            cost,
        )
        return resp

    async def _with_retries(self, provider: LLMProvider, req: LLMRequest) -> LLMResponse:
        for wait in BACKOFF_S:
            try:
                return await provider.generate(req)
            except LLMRetryable as e:
                log.warning("LLM を再試行します（%.0f 秒後）: %s", wait, e)
                await self._sleep(wait)
        return await provider.generate(req)  # 最後の 1 回は失敗をそのまま伝える

    async def stream(
        self, req: LLMRequest, *, mode: Mode = "auto", record: dict[str, Any] | None = None
    ) -> AsyncIterator[str | LLMResponse]:
        """文章を少しずつ返し、最後に LLMResponse を 1 つ返す（申請書の起草など）。

        探す順番は generate と同じ（キャッシュ → 記録 → 実際の API）。記録やキャッシュの文章も
        小分けにして流すので、画面の見え方は変わらない。再試行は、まだ何も流していないときだけ。
        """
        key = req.cache_key(provider_for(req.model))
        if mode != "live":
            hit = await self.store.get(key)
            if hit is None:
                try:
                    hit = await self.replay.generate(req)
                except ReplayMiss:
                    if mode == "replay":
                        raise
            if hit is not None:
                async for x in replay_stream(hit, self.settings.replay_stream_cps):
                    yield x
                return

        provider = self._live(req.model)
        if provider is None:
            raise LLMUnavailable("API キーが設定されていないため、記録済みの結果しか使えません")
        if await self.store.spent_today_jpy() >= self.settings.llm_daily_budget_jpy:
            raise LLMUnavailable("今日の上限額に達しました。明日また試してください")

        final: LLMResponse | None = None
        for attempt, wait in enumerate((*BACKOFF_S, None)):
            started = False
            try:
                async for x in provider.stream(req):
                    if isinstance(x, LLMResponse):
                        final = x
                    else:
                        started = True
                        yield x
                break
            except LLMRetryable as e:
                if started or wait is None:
                    raise
                log.warning("LLM を再試行します（%d 回目、%.0f 秒後）: %s", attempt + 1, wait, e)
                await self._sleep(wait)
        assert final is not None
        cost = estimate_jpy(final.model, final.usage, self.settings.usd_jpy)
        final = replace(final, cost_jpy=cost, source="live")
        await self.store.put(key, req, final)
        if record is not None:
            write_replay(self.settings.replay_dir, req, final, meta=record)
        yield final
