"""LLM 層：キャッシュ・記録・実際の呼び出しの順序、上限額、再試行、鍵。"""

from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import SecretStr

from app.core.config import Settings
from app.llm.pricing import estimate_jpy
from app.llm.providers.fake import FakeProvider
from app.llm.providers.replay import write_replay
from app.llm.service import LLMService, MemoryCallStore, live_provider
from app.llm.types import (
    ImagePart,
    LLMRequest,
    LLMRetryable,
    LLMUnavailable,
    ReplayMiss,
    TextPart,
    Usage,
)

SCHEMA = {"type": "object", "properties": {"n": {"type": "integer"}}, "required": ["n"]}


def _req(text: str = "見積", identity: str | None = None) -> LLMRequest:
    return LLMRequest(
        task="extract",
        model="gemini-3.5-flash-lite",
        system="読む",
        parts=[TextPart(text)],
        schema=SCHEMA,
        prompt_version="1",
        identity=identity,
    )


def _svc(
    tmp_path: Path, fake: FakeProvider | None, **kw: object
) -> tuple[LLMService, MemoryCallStore, list[float]]:
    settings = Settings(domain_dir=tmp_path, **kw)  # type: ignore[arg-type]
    store = MemoryCallStore()
    slept: list[float] = []

    async def sleep(s: float) -> None:
        slept.append(s)

    return LLMService(settings, store, live=lambda _m: fake, sleep=sleep), store, slept


async def test_live_then_cache(tmp_path: Path) -> None:
    fake = FakeProvider(lambda _r: {"n": 1})
    svc, store, _ = _svc(tmp_path, fake)
    first = await svc.generate(_req())
    second = await svc.generate(_req())
    assert first.source == "live" and first.data == {"n": 1}
    assert second.source == "cache" and second.cost_jpy == 0.0
    assert len(fake.calls) == 1
    assert first.cost_jpy is not None and first.cost_jpy > 0  # 単価表から推定
    assert store.spent == first.cost_jpy


async def test_recorded_reply_is_used_without_a_key(tmp_path: Path) -> None:
    fake = FakeProvider(lambda _r: {"n": 7})
    svc, _, _ = _svc(tmp_path, fake)
    await svc.generate(_req(), mode="live", record={"file": "Q-1.pdf"})
    recorded = next((tmp_path / "replays" / "extract").glob("*.json"))
    assert '"file": "Q-1.pdf"' in recorded.read_text()

    keyless, _, _ = _svc(tmp_path, None)  # キーなし・キャッシュは空
    resp = await keyless.generate(_req())
    assert resp.source == "replay" and resp.data == {"n": 7} and resp.cost_jpy == 0.0


async def test_without_key_or_record_it_says_so(tmp_path: Path) -> None:
    svc, _, _ = _svc(tmp_path, None)
    with pytest.raises(LLMUnavailable, match="API キー"):
        await svc.generate(_req())
    with pytest.raises(ReplayMiss):
        await svc.generate(_req(), mode="replay")


async def test_daily_budget_stops_live_calls(tmp_path: Path) -> None:
    fake = FakeProvider(lambda _r: {"n": 1})
    svc, store, _ = _svc(tmp_path, fake, llm_daily_budget_jpy=1.0)
    store.spent = 1.0
    with pytest.raises(LLMUnavailable, match="上限額"):
        await svc.generate(_req())
    assert fake.calls == []


async def test_retries_transient_errors_with_backoff(tmp_path: Path) -> None:
    outcomes: list[object] = [LLMRetryable("429"), LLMRetryable("503"), {"n": 3}]
    fake = FakeProvider(lambda _r: outcomes.pop(0))  # type: ignore[arg-type,return-value]
    svc, _, slept = _svc(tmp_path, fake)
    resp = await svc.generate(_req())
    assert resp.data == {"n": 3} and len(fake.calls) == 3 and slept == [2.0, 8.0]


async def test_gives_up_after_retries(tmp_path: Path) -> None:
    fake = FakeProvider(lambda _r: LLMRetryable("503"))
    svc, _, _ = _svc(tmp_path, fake)
    with pytest.raises(LLMRetryable):
        await svc.generate(_req())
    assert len(fake.calls) == 3


def test_cache_key_follows_content_or_identity() -> None:
    assert _req("a").cache_key("gemini") != _req("b").cache_key("gemini")
    # 日付を写した原本（中身が違う）でも、同じ identity なら同じ鍵
    assert _req("a", identity="doc:1").cache_key("gemini") == _req("b", identity="doc:1").cache_key(
        "gemini"
    )
    img = LLMRequest("extract", "m", "s", [ImagePart(b"\xff\xd8")], SCHEMA, "1")
    assert img.cache_key("gemini") != _req().cache_key("gemini")
    changed = LLMRequest(
        "extract", "gemini-3.5-flash-lite", "読む", [TextPart("見積")], {"type": "object"}, "1"
    )
    assert changed.cache_key("gemini") != _req().cache_key("gemini")  # 型が変われば別の鍵


def test_estimate_uses_versioned_model_names() -> None:
    assert estimate_jpy("claude-haiku-4-5-20251001", Usage(1_000_000, 0), usd_jpy=150) == 150.0
    assert estimate_jpy("unknown-model", Usage(10, 10), usd_jpy=150) is None


def test_keys_are_read_from_standard_names_and_never_printed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "test-not-a-real-key")
    s = Settings(llm_provider="gemini")
    assert isinstance(s.gemini_api_key, SecretStr)
    assert "test-not-a-real-key" not in repr(s)
    assert live_provider(s, "gemini-3.5-flash-lite") is not None
    assert live_provider(Settings(llm_provider="replay"), "gemini-3.5-flash-lite") is None


def test_write_replay_is_stable_json(tmp_path: Path) -> None:
    from app.llm.types import LLMResponse

    p = write_replay(tmp_path, _req(), LLMResponse({"n": 1}, "gemini", "m"), meta={})
    assert p.parent.name == "extract" and p.suffix == ".json"


def _text_req(text: str = "書く") -> LLMRequest:
    return LLMRequest(
        task="draft", model="gemini-3.5-flash-lite", system="書く", parts=[TextPart(text)],
        schema=None, prompt_version="1",
    )  # fmt: skip


async def _collect(it) -> tuple[str, object]:
    text, final = [], None
    async for x in it:
        if isinstance(x, str):
            text.append(x)
        else:
            final = x
    return "".join(text), final


async def test_stream_live_then_from_cache(tmp_path: Path) -> None:
    fake = FakeProvider(lambda _r: {"text": "選定理由は納期である。" * 3})
    svc, _store, _ = _svc(tmp_path, fake)
    text, final = await _collect(svc.stream(_text_req()))
    assert text == "選定理由は納期である。" * 3 and final.source == "live"  # type: ignore[attr-defined]
    text2, final2 = await _collect(svc.stream(_text_req()))
    assert text2 == text and final2.source == "cache" and len(fake.calls) == 1  # type: ignore[attr-defined]


async def test_stream_retries_only_before_anything_is_shown(tmp_path: Path) -> None:
    outcomes: list[object] = [LLMRetryable("503"), {"text": "ok"}]
    fake = FakeProvider(lambda _r: outcomes.pop(0))  # type: ignore[arg-type,return-value]
    svc, _, slept = _svc(tmp_path, fake)
    text, _ = await _collect(svc.stream(_text_req()))
    assert text == "ok" and slept == [2.0]


def test_blank_api_keys_mean_no_key(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    """公開用サーバの .env の「GEMINI_API_KEY=」（空）は、キーなし＝記録済みの応答だけで動く。"""
    from app.core.config import Settings
    from app.llm.service import live_provider

    monkeypatch.setenv("GEMINI_API_KEY", "")
    monkeypatch.setenv("DEEPSEEK_API_KEY", "  ")
    s = Settings(llm_provider="auto")
    assert s.gemini_api_key is None and s.deepseek_api_key is None
    assert live_provider(s, "gemini-3.5-flash-lite") is None
