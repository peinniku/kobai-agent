"""見積の抽出：前処理 → LLM → 検証・正規化 → 必要なら上位モデルで 1 回だけやり直す。"""

from __future__ import annotations

import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field, replace
from datetime import date
from typing import Any

from app.core.config import Settings
from app.domain.schema import PurchaseRequest
from app.ingest.normalize import QuoteDraft, SupplierLike, build_draft
from app.ingest.preprocess import PREPROCESS_VERSION, DocumentView, preprocess
from app.ingest.prompt import PROMPT_VERSION, SCHEMA, SYSTEM, build_parts, request_context
from app.llm.service import LLMService, Mode
from app.llm.types import LLMError, LLMRequest, LLMResponse, LLMUnavailable

TASK = "extract"


@dataclass(frozen=True)
class DateTranslation:
    """デモ用に日付を写した原本を、基準日の原本の記録で答えるための置き換え。"""

    substitutions: dict[str, str]  # 原本の文字列（基準日 → デモの日付）
    shift: Callable[[date], date]  # ISO の日付（value）を写す

    _ISO = re.compile(r"^\d{4}-\d{2}-\d{2}$")

    def apply(self, obj: Any) -> Any:
        if isinstance(obj, dict):
            return {k: self.apply(v) for k, v in obj.items()}
        if isinstance(obj, list):
            return [self.apply(v) for v in obj]
        if isinstance(obj, str):
            if self._ISO.match(obj):
                return self.shift(date.fromisoformat(obj)).isoformat()
            if not self.substitutions:
                return obj
            # 一度に置き換える（順に置き換えると、置き換えた後の日付がまた別の日付に置き換わる）
            keys = sorted(self.substitutions, key=len, reverse=True)
            pattern = re.compile("|".join(re.escape(k) for k in keys))
            return pattern.sub(lambda m: self.substitutions[m.group()], obj)
        return obj


@dataclass
class Attempt:
    model: str
    response: LLMResponse
    draft: QuoteDraft


@dataclass
class Extraction:
    view: DocumentView
    draft: QuoteDraft
    attempts: list[Attempt] = field(default_factory=list)

    @property
    def escalated(self) -> bool:
        return len(self.attempts) > 1

    @property
    def chosen(self) -> Attempt:
        return next(a for a in self.attempts if a.draft is self.draft)

    @property
    def cost_jpy(self) -> float:
        return sum(a.response.cost_jpy or 0 for a in self.attempts)

    @property
    def latency_ms(self) -> int:
        return sum(a.response.latency_ms for a in self.attempts)


def prompt_version() -> str:
    return f"{PROMPT_VERSION}.{PREPROCESS_VERSION}"


async def extract_quote(
    *,
    filename: str,
    data: bytes,
    request: PurchaseRequest,
    suppliers: Sequence[SupplierLike],
    llm: LLMService,
    settings: Settings,
    mode: Mode = "auto",
    record: dict[str, Any] | None = None,
    identity: str | None = None,
    translate: DateTranslation | None = None,
    model: str | None = None,
    escalate: bool = True,
) -> Extraction:
    """原本 1 通を読む。LLM が使えなければ LLMUnavailable / ReplayMiss をそのまま伝える。"""
    view = preprocess(filename, data)
    context = request_context(request, [(r.id, r.text) for r in request.requirements])
    base = LLMRequest(
        task=TASK,
        model=model or settings.llm_model_extract,
        system=SYSTEM,
        parts=build_parts(view, context),
        schema=SCHEMA,
        prompt_version=prompt_version(),
        identity=identity,
    )

    def draft_of(resp: LLMResponse) -> QuoteDraft:
        raw = translate.apply(resp.data) if translate else resp.data
        return build_draft(
            raw,
            document_text=view.plain_text() if view.kind == "text" else None,
            request_unit=request.unit,
            requirement_ids=[r.id for r in request.requirements],
            suppliers=suppliers,
            request_quantity=request.quantity,
        )

    first = await llm.generate(base, mode=mode, record=record)
    out = Extraction(view=view, draft=draft_of(first))
    out.attempts.append(Attempt(base.model, first, out.draft))

    target = settings.llm_model_extract_escalate
    if escalate and out.draft.key_issues and target != base.model:
        req2 = replace(base, model=target)
        try:
            second = await llm.generate(req2, mode=mode, record=record)
        except (LLMUnavailable, LLMError):
            return out  # 上位モデルが使えなければ、最初の結果を人に回す
        d2 = draft_of(second)
        out.attempts.append(Attempt(target, second, d2))
        if len(d2.key_issues) < len(out.draft.key_issues):
            out.draft = d2
    return out
