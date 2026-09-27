"""デモの見積を「原本の取り込み」経由で作る（シード用）。

1. 案件 YAML の見積から、デモの日付へ写した原本を作って保存する。
2. 基準日の原本の記録（domain/replays/）で読み取る。記録がなければ理想の読み取り手（oracle）で読む。
3. 確定値は YAML の正解（デモの日付）にする。読み取りが正解と違った項目は、
   「購買担当が原本を見て直した」ものとして出所に残す（実際の業務と同じ形）。
"""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Any

from pydantic_core import to_jsonable_python
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.docgen import render
from app.domain.loader import World
from app.domain.schema import CaseFile, Quote
from app.eval.oracle import oracle_answer
from app.ingest import service
from app.ingest.extract import DateTranslation, extract_quote, prompt_version
from app.ingest.normalize import QuoteDraft, SupplierRef, build_draft, relative_days
from app.ingest.preprocess import preprocess
from app.llm.service import LLMService, MemoryCallStore
from app.llm.types import ReplayMiss
from app.models import Case, CaseQuote, QuoteDocument, QuoteExtraction
from app.seed.dates import DateMapper

log = logging.getLogger(__name__)


def demo_truth(q: Quote, mapper: DateMapper) -> dict[str, Any]:
    """デモの日付での確定値（CaseQuote.data）。"""
    data = q.model_dump(mode="json", exclude={"document"})
    data["issued_on"] = mapper(q.issued_on).isoformat()
    data["valid_until"] = mapper(q.valid_until).isoformat() if q.valid_until else None
    hints = q.document.model_dump() if q.document else {}
    if q.valid_until and any(relative_days(r) for r in hints.get("remarks", [])):
        # 「発行日より 30 日間」と書いた原本：有効期限は、写した発行日から暦日で数える
        data["valid_until"] = (mapper(q.issued_on) + (q.valid_until - q.issued_on)).isoformat()
    if q.delivery.kind != "unspecified":
        data["delivery"]["date"] = mapper(q.delivery.date).isoformat()
    return data


def _differs(draft: QuoteDraft, truth: Quote) -> dict[str, Any]:
    """読み取りが正解と違った項目（出所の場所 → 読み取った値）。"""
    out: dict[str, Any] = {}

    def cmp(path: str, got: Any, want: Any) -> None:
        if got != want:
            out[path] = got

    cmp("supplier_name", draft.supplier_code, truth.supplier)
    cmp("valid_until", draft.valid_until, truth.valid_until)
    for i, want in enumerate(truth.lines):
        got = draft.lines[i] if i < len(draft.lines) else None
        for f in ("quantity", "unit_price", "amount"):
            cmp(f"lines[{i}].{f}", getattr(got, f, None), getattr(want, f))
    # 小計の欄がない原本（メールなど）では、判定と同じく明細の合計を小計とみなす
    lines_sum = sum(li.amount or 0 for li in draft.lines)
    subtotal = draft.stated_subtotal if draft.stated_subtotal is not None else lines_sum
    cmp("stated_subtotal", subtotal, truth.stated_subtotal)
    cmp("discount", draft.discount, truth.discount)
    cmp("min_order_qty", draft.min_order_qty, truth.min_order_qty)
    cmp("shipping", draft.shipping, truth.shipping)
    if truth.delivery.kind != "unspecified" or draft.delivery.kind != "unspecified":
        cmp("delivery", draft.delivery, truth.delivery)
    return {k: to_jsonable_python(v) for k, v in out.items()}


async def seed_documents(
    session: AsyncSession,
    world: World,
    cf: CaseFile,
    case: Case,
    mapper: DateMapper,
    truths: dict[str, dict[str, Any]],
    at: dict[str, datetime],
    settings: Settings,
) -> None:
    """truths：見積 id → デモの日付の確定値（CaseQuote.data）。at：見積 id → 受け付けた日時。"""
    target = mapper(world.company.anchor)
    suppliers = [SupplierRef(s.code, s.name, s.name_en) for s in world.suppliers]
    llm = LLMService(settings, MemoryCallStore())  # 記録を読むだけ（API は呼ばない）
    for q in cf.quotes:
        anchor = render(world, cf, q)
        shifted = render(world, cf, q, mapper)
        translate = DateTranslation(shifted.substitutions, mapper)
        fixture = {
            "quote": q.id, "anchor_sha256": anchor.sha256, "anchor": world.company.anchor.isoformat(),
            "target": target.isoformat(), "substitutions": shifted.substitutions,
        }  # fmt: skip
        (row,) = await service.receive(
            session, case, [(shifted.filename, shifted.content)], user=None, source="seed",
            fixture=fixture, received_at=at[q.id],
        )  # fmt: skip
        row.key = q.id
        try:
            out = await extract_quote(
                filename=shifted.filename, data=shifted.content, request=cf.request,
                suppliers=suppliers, llm=llm, settings=settings, mode="replay",
                identity=f"doc:{anchor.sha256}", translate=translate,
            )  # fmt: skip
            draft, meta = out.draft, out.chosen.response
            source, model, version = "replay", meta.model, meta.model_version
        except ReplayMiss:
            # 記録がまだない（M3-7 の前）：理想の読み取り手の答えで出所を作る
            view = preprocess(anchor.filename, anchor.content)
            shifted_view = preprocess(shifted.filename, shifted.content)
            draft = build_draft(
                translate.apply(oracle_answer(world, cf, q, view)),
                document_text=shifted_view.plain_text() if shifted_view.kind == "text" else None,
                request_unit=cf.request.unit, requirement_ids=[r.id for r in cf.request.requirements],
                suppliers=suppliers,
            )  # fmt: skip
            source, model, version = "oracle", None, None
        truth_quote = Quote.model_validate({**truths[q.id], "id": q.id})
        diffs = _differs(draft, truth_quote)
        edits = [
            {"path": p, "value": None, "before": was, "by": "購買担当", "at": at[q.id].isoformat()}
            for p, was in diffs.items()
        ]
        doc = await session.get_one(QuoteDocument, row.document_id)
        doc.format = preprocess(shifted.filename, shifted.content).format
        ext = await session.scalar(
            select(QuoteExtraction).where(QuoteExtraction.document_id == row.document_id)
        )
        assert ext is not None
        ext.status, ext.source, ext.model, ext.model_version = "confirmed", source, model, version
        ext.provider = "gemini" if source == "replay" else source
        ext.prompt_version, ext.draft, ext.edits = (
            prompt_version(),
            draft.model_dump(mode="json"),
            edits,
        )
        _confirm(row, truths[q.id], draft, edits)


def _confirm(
    row: CaseQuote, data: dict[str, Any], draft: QuoteDraft, edits: list[dict[str, Any]]
) -> None:
    row.data = data
    row.supplier_code = data["supplier"]
    row.provenance = service.provenance(draft, edits)
    row.status = "active"
