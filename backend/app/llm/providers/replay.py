"""記録済みの応答（domain/replays/）。API キーのない環境・CI・公開デモで使う。

1 回の呼び出し ＝ 1 ファイル：replays/<用途>/<鍵>.json。鍵は LLMRequest.cache_key。
記録は実際に呼んだプロバイダの名前で鍵を作るので、同じ要求なら同じファイルに当たる。
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from app.llm.types import LLMRequest, LLMResponse, ReplayMiss, Usage, chunks


def provider_for(model: str) -> str:
    """モデル名から、記録を作ったプロバイダを決める（鍵の一部になる）。"""
    if model.startswith("claude"):
        return "anthropic"
    if model.startswith("deepseek"):
        return "deepseek"
    return "gemini"


def replay_path(root: Path, req: LLMRequest) -> Path:
    return root / req.task / f"{req.cache_key(provider_for(req.model))}.json"


class ReplayProvider:
    name = "replay"

    def stream(self, req: LLMRequest) -> AsyncIterator[str | LLMResponse]:
        async def run() -> AsyncIterator[str | LLMResponse]:
            resp = await self.generate(req)
            async for x in replay_stream(resp):
                yield x

        return run()

    def __init__(self, root: Path) -> None:
        self.root = root

    async def generate(self, req: LLMRequest) -> LLMResponse:
        path = replay_path(self.root, req)
        if not path.exists():
            raise ReplayMiss("この入力に対する AI の記録がありません")
        rec: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
        u = rec.get("usage", {})
        return LLMResponse(
            data=rec["response"],
            provider=rec["provider"],
            model=rec["model"],
            model_version=rec.get("model_version"),
            usage=Usage(u.get("input_tokens", 0), u.get("output_tokens", 0)),
            latency_ms=rec.get("latency_ms", 0),
            cost_jpy=0.0,  # 記録を読むだけなので費用はかからない
            source="replay",
        )


async def replay_stream(resp: LLMResponse, cps: float = 0) -> AsyncIterator[str | LLMResponse]:
    """記録・キャッシュの文章を小分けにして流す（画面の見え方を実際の API と同じにする）。

    cps は 1 秒あたりの文字数（0 なら待たない。テスト）。デモでは実際のモデルが書く速さに近づける。
    """
    import asyncio

    for c in chunks(str(resp.data.get("text", "")), size=6):
        yield c
        await asyncio.sleep(len(c) / cps if cps > 0 else 0)
    yield resp


def write_replay(root: Path, req: LLMRequest, resp: LLMResponse, meta: dict[str, Any]) -> Path:
    """実際に呼んだ結果を記録する。meta には原本のファイル名など、人が読むための情報を入れる。"""
    path = replay_path(root, req)
    path.parent.mkdir(parents=True, exist_ok=True)
    rec = {
        "key": path.stem,
        "task": req.task,
        "provider": resp.provider,
        "model": resp.model,
        "model_version": resp.model_version,
        "prompt_version": req.prompt_version,
        "schema_version": req.schema_version,
        "recorded_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "meta": meta,
        "usage": {
            "input_tokens": resp.usage.input_tokens,
            "output_tokens": resp.usage.output_tokens,
        },
        "latency_ms": resp.latency_ms,
        "cost_jpy": resp.cost_jpy,
        "response": resp.data,
    }
    path.write_text(json.dumps(rec, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return path
