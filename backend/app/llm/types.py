"""LLM 層の共通の型（docs/m3_ingest.md §6.1）。どのプロバイダもこの形で受けて返す。"""

from __future__ import annotations

import hashlib
import json
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol

ProviderName = Literal["gemini", "anthropic", "replay", "fake"]


@dataclass(frozen=True)
class TextPart:
    text: str

    def digest(self) -> str:
        return hashlib.sha256(self.text.encode()).hexdigest()


@dataclass(frozen=True)
class ImagePart:
    data: bytes
    mime_type: str = "image/jpeg"

    def digest(self) -> str:
        return hashlib.sha256(self.data).hexdigest()


Part = TextPart | ImagePart


@dataclass(frozen=True)
class LLMRequest:
    task: str  # 用途：extract など
    model: str
    system: str
    parts: list[Part]
    schema: dict[str, Any] | None  # 返してほしい JSON の型（JSON Schema）。None なら文章で返す
    prompt_version: str
    temperature: float = 0.0
    max_output_tokens: int = 8192
    # キャッシュの鍵を「中身のハッシュ」ではなくこの値で作る（デモ用に日付を写した原本を、
    # 基準日の原本の記録で答えるときに使う）
    identity: str | None = None

    @property
    def schema_version(self) -> str:
        return hashlib.sha256(json.dumps(self.schema, sort_keys=True).encode()).hexdigest()[:12]

    def cache_key(self, provider: str) -> str:
        """同じ鍵なら同じ応答を返してよい、という単位。"""
        body = {
            "provider": provider,
            "model": self.model,
            "task": self.task,
            "prompt_version": self.prompt_version,
            "schema_version": self.schema_version,
            "system": hashlib.sha256(self.system.encode()).hexdigest(),
            "content": self.identity or [p.digest() for p in self.parts],
            "temperature": self.temperature,
        }
        return hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()


@dataclass(frozen=True)
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0


@dataclass(frozen=True)
class LLMResponse:
    data: dict[str, Any]
    provider: str
    model: str
    model_version: str | None = None  # API が返した実際の版
    usage: Usage = field(default_factory=Usage)
    latency_ms: int = 0
    cost_jpy: float | None = None  # 推定（単価表が確かめられていないときも値は出す）
    source: Literal["live", "cache", "replay", "fake"] = "live"


class LLMError(Exception):
    """LLM の呼び出しに失敗した。"""


class LLMRetryable(LLMError):
    """時間をおけば通る見込みがある（429・5xx・時間切れ）。"""


class LLMUnavailable(LLMError):
    """キーがない、1 日の上限額に達した、など。記録済みの応答で動くしかない。"""


class ReplayMiss(LLMUnavailable):
    """replay に記録がない。"""


class LLMProvider(Protocol):
    name: str

    async def generate(self, req: LLMRequest) -> LLMResponse: ...

    def stream(self, req: LLMRequest) -> AsyncIterator[str | LLMResponse]:
        """文章を少しずつ返し、最後に LLMResponse（data={"text": 全文}）を 1 つ返す。"""
        ...


def chunks(text: str, size: int = 12) -> list[str]:
    """記録・キャッシュの文章を、流れて見えるように小分けにする。"""
    return [text[i : i + size] for i in range(0, len(text), size)]
