"""取り込みの業務処理（docs/m3_ingest.md §7〜8）：原本の受け付け、読み取り、人の修正、確定、取消。

見積の状態（case_quote.status）
    reading（読み取り中）→ review（確認待ち）→ active（比較に入る）
    どこからでも cancelled（取消）へ。取消は restore で元に戻せる。
読み取れなかったとき（形式が読めない・API が使えない）は、空の下書きで review にし、人が手で埋める。
"""

from __future__ import annotations

import hashlib
import logging
import mimetypes
import re
from datetime import UTC, date, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.clock import today
from app.core.config import Settings
from app.core.db import get_sessionmaker
from app.domain.schema import Quote, QuoteFormat
from app.ingest import storage
from app.ingest.extract import DateTranslation, extract_quote, prompt_version
from app.ingest.normalize import Issue, QuoteDraft, SupplierRef
from app.ingest.preprocess import UnsupportedDocument
from app.llm.service import DbCallStore, LLMService, Mode
from app.llm.types import LLMError, LLMUnavailable
from app.models import Case, CaseEvent, CaseQuote, QuoteDocument, QuoteExtraction, Supplier, User
from app.seed.dates import DateMapper

log = logging.getLogger(__name__)

# 前処理で判定した形式 → 判定エンジンの見積の形式
_FORMAT: dict[str, QuoteFormat] = {
    "xlsx": "xlsx", "pdf": "pdf", "scan_pdf": "scan_pdf", "image": "scan_jpg", "csv": "csv_sjis",
    "docx": "docx", "html": "html", "eml": "mail_body",
}  # fmt: skip


class IngestError(Exception):
    """利用者に伝える、取り込みの操作の失敗（HTTP 409 にする）。"""


async def load_case(db: AsyncSession, case_no: str) -> Case | None:
    return await db.scalar(
        select(Case).options(selectinload(Case.requirements)).where(Case.case_no == case_no)
    )


async def _next_key(db: AsyncSession, case: Case) -> str:
    keys = set((await db.scalars(select(CaseQuote.key).where(CaseQuote.case_id == case.id))).all())
    n = len(keys) + 1
    while (key := f"Q-{case.case_no[-4:]}-{n:02d}") in keys:
        n += 1
    return key


async def duplicate_of(db: AsyncSession, case: Case, data: bytes) -> str | None:
    """同じ案件に、同じ中身の原本がすでに入っていれば、その見積の鍵（取り消したものは数えない）。"""
    sha = hashlib.sha256(data).hexdigest()
    return await db.scalar(
        select(CaseQuote.key)
        .join(QuoteDocument, QuoteDocument.id == CaseQuote.document_id)
        .where(CaseQuote.case_id == case.id, CaseQuote.status != "cancelled",
               QuoteDocument.sha256 == sha)
    )  # fmt: skip


async def receive(
    db: AsyncSession,
    case: Case,
    files: list[tuple[str, bytes]],
    *,
    user: User | None,
    source: str = "upload",
    fixture: dict[str, Any] | None = None,
    received_at: datetime | None = None,
) -> list[CaseQuote]:
    """原本を保存し、見積を「読み取り中」で作る。読み取りは read() で行う。"""
    out = []
    for filename, data in files:
        rel, sha = storage.save(data, filename)
        doc = QuoteDocument(
            case_id=case.id, filename=filename,
            media_type=mimetypes.guess_type(filename)[0] or "application/octet-stream",
            size=len(data), sha256=sha, storage_path=rel, source=source,
            uploaded_by=user.id if user else None, fixture=fixture,
        )  # fmt: skip
        if received_at:
            doc.received_at = received_at
        db.add(doc)
        await db.flush()
        q = CaseQuote(
            case_id=case.id, key=await _next_key(db, case), supplier_code=None, status="reading",
            data=None, document_id=doc.id, provenance={},
        )  # fmt: skip
        if received_at:
            q.received_at = received_at
        db.add(q)
        db.add(QuoteExtraction(document_id=doc.id, status="reading", edits=[]))
        event = CaseEvent(case_id=case.id, actor_id=user.id if user else None, type="quote.received",
                          data={"quote": q.key, "file": filename})  # fmt: skip
        if received_at:
            event.at = received_at  # シードの原本は、デモの世界で届いた日時に
        db.add(event)
        await db.flush()
        out.append(q)
    return out


async def rows_for(
    db: AsyncSession, case: Case, key: str
) -> tuple[CaseQuote, QuoteDocument, QuoteExtraction]:
    q = await db.scalar(select(CaseQuote).where(CaseQuote.case_id == case.id, CaseQuote.key == key))
    if q is None or q.document_id is None:
        raise LookupError(key)
    doc = await db.get_one(QuoteDocument, q.document_id)
    ext = await db.scalar(select(QuoteExtraction).where(QuoteExtraction.document_id == doc.id))
    assert ext is not None
    return q, doc, ext


def translation_of(doc: QuoteDocument) -> tuple[str | None, DateTranslation | None]:
    """デモの原本なら、記録を引く鍵（基準日の原本）と日付の置き換え。"""
    fx = doc.fixture
    if not fx:
        return None, None
    mapper = DateMapper(date.fromisoformat(fx["anchor"]), date.fromisoformat(fx["target"]))
    return f"doc:{fx['anchor_sha256']}", DateTranslation(fx["substitutions"], mapper)


async def read(
    db: AsyncSession,
    case: Case,
    key: str,
    *,
    settings: Settings,
    mode: Mode = "auto",
    record: dict[str, Any] | None = None,
) -> QuoteExtraction:
    q, doc, ext = await rows_for(db, case, key)
    from app.modules.cases.evaluation import purchase_request

    identity, translate = translation_of(doc)
    try:
        out = await extract_quote(
            filename=doc.filename, data=storage.load(doc.storage_path),
            request=purchase_request(case), suppliers=[SupplierRef(x.code, x.name, x.name_en) for x in await db.scalars(select(Supplier))],
            llm=LLMService(settings, DbCallStore(db)), settings=settings, mode=mode, record=record,
            identity=identity, translate=translate,
        )  # fmt: skip
    except UnsupportedDocument as e:
        _to_manual(q, ext, str(e))
    except LLMUnavailable as e:
        _to_manual(q, ext, f"自動で読み取れませんでした（{e}）。原本を見ながら入力してください")
    except LLMError as e:
        log.exception("見積の読み取りに失敗 %s", key)
        _to_manual(q, ext, f"自動で読み取れませんでした（{e}）。原本を見ながら入力してください")
    except Exception:
        # 想定外の失敗でも「読み取り中」のまま止めない（人の入力に回す）
        log.exception("見積の読み取りで想定外の失敗 %s", key)
        _to_manual(q, ext, "自動で読み取れませんでした。原本を見ながら入力してください")
    else:
        a = out.chosen
        doc.format = out.view.format
        ext.status, ext.error = "review", None
        ext.draft = out.draft.model_dump(mode="json")
        ext.provider, ext.model = a.response.provider, a.response.model
        ext.model_version, ext.prompt_version = a.response.model_version, prompt_version()
        ext.escalated, ext.source = out.escalated, a.response.source
        ext.input_tokens = sum(x.response.usage.input_tokens for x in out.attempts)
        ext.output_tokens = sum(x.response.usage.output_tokens for x in out.attempts)
        ext.cost_jpy, ext.latency_ms = out.cost_jpy, out.latency_ms
        q.status, q.supplier_code = "review", out.draft.supplier_code
    sup = await db.get(Supplier, q.supplier_code) if q.supplier_code else None
    db.add(CaseEvent(case_id=case.id, actor_id=None, type="quote.read",
                     data={"quote": key, "ok": ext.error is None,
                           "supplier_name": sup.name if sup else None}))  # fmt: skip
    await db.flush()
    return ext


def _to_manual(q: CaseQuote, ext: QuoteExtraction, message: str) -> None:
    ext.status, ext.error, ext.source = "review", message, "manual"
    ext.draft = QuoteDraft(
        issues=[Issue(field="document", kind="unreadable", message=message)]
    ).model_dump(mode="json")
    q.status = "review"


async def read_in_background(case_no: str, key: str, settings: Settings) -> None:
    """アップロードの応答を返した後に読む（自前のセッションで）。"""
    async with get_sessionmaker()() as db:
        try:
            case = await load_case(db, case_no)
            assert case is not None
            await read(db, case, key, settings=settings)
            await db.commit()
        except Exception:
            log.exception("見積の読み取り（裏側）に失敗 %s %s", case_no, key)
            await db.rollback()


# ---- 人の修正・確認・確定 ------------------------------------------------------------

_PATH = re.compile(r"([a-z_]+)|\[(\d+)\]")


def set_path(obj: Any, path: str, value: Any) -> Any:
    """「lines[0].unit_price」「shipping」のような場所に値を置き、前の値を返す。"""
    keys: list[str | int] = [int(i) if i else n for n, i in _PATH.findall(path)]
    if not keys:
        raise ValueError(path)
    cur: Any = obj
    for k in keys[:-1]:
        cur = cur[k]
    last: Any = keys[-1]
    before = (
        cur[last]
        if (isinstance(cur, list) and isinstance(last, int) and last < len(cur))
        or (isinstance(cur, dict) and last in cur)
        else None
    )
    if isinstance(cur, list) and isinstance(last, int) and last == len(cur):
        cur.append(value)  # 明細の行を足す
    else:
        cur[last] = value
    return before


# 画面で直す場所と、読み取りの項目の名前が違うもの（仕入先は名前を読んでコードを選ぶ）
_ALIASES = {"supplier_code": "supplier_name"}


def _covers(path: str, field: str) -> bool:
    path = _ALIASES.get(path, path)
    return (
        field == path
        or field.startswith(path + ".")
        or field.startswith(path + "[")
        or (path.startswith(field + ".") or path.startswith(field + "["))
    )


def apply_edits(ext: QuoteExtraction, edits: list[dict[str, Any]], *, user: User) -> QuoteDraft:
    """人の修正を下書きに当てる。直した項目の「要確認」は消え、出所は「人の修正」になる。"""
    raw = dict(ext.draft or {})
    log_ = list(ext.edits or [])
    at = datetime.now(UTC).isoformat(timespec="seconds")
    for e in edits:
        before = set_path(raw, e["path"], e["value"])
        log_.append(
            {"path": e["path"], "value": e["value"], "before": before, "by": user.name, "at": at}
        )
    draft = QuoteDraft.model_validate(raw)
    paths = [e["path"] for e in edits]
    # 直した項目の「要確認」は消す。「自動で読めなかった」は、人が入力を始めたら役目を終える
    draft.issues = [
        i
        for i in draft.issues
        if i.field != "document" and not any(_covers(p, i.field) for p in paths)
    ]
    ext.draft, ext.edits = draft.model_dump(mode="json"), log_
    return draft


def quote_of(q: CaseQuote, doc: QuoteDocument, draft: QuoteDraft) -> Quote | None:
    return draft.to_quote(
        quote_id=q.key, fmt=_FORMAT.get(doc.format or "", "pdf"),
        channel="mail" if doc.source == "mail" else "upload",
        fallback_issued=doc.received_at.date(),
    )  # fmt: skip


async def preview(
    db: AsyncSession, case: Case, q: CaseQuote, doc: QuoteDocument, draft: QuoteDraft
) -> dict[str, Any]:
    """いまの下書きで比較に入れたら、総調達コストと判定がどうなるか（確定の前に見せる）。"""
    from app.modules.cases.evaluation import build_input, safe_evaluate

    quote = quote_of(q, doc, draft)
    if quote is None:
        reason = (
            "仕入先を選んでください"
            if draft.supplier_code is None
            else "明細の単価・数量・金額を入れてください"
        )
        return {"ready": False, "reason": reason}
    ci, _ = await build_input(db, case, override={q.key: quote})
    whole = safe_evaluate(ci, today())
    ev = whole.quotes.get(q.key)
    if ev is None:  # 案件そのものが規程の対象外：見積ごとの判定はしない
        stop = [f for f in whole.case_findings.values() if f.result == "out_of_scope"]
        return {
            "ready": True,
            "findings": [
                {"rule_id": f.rule_id, "result": f.result, "message": f.message} for f in stop
            ],
        }
    return {
        "ready": True,
        "total": ev.total,
        "arrival": ev.arrival,
        "findings": [
            {"rule_id": f.rule_id, "result": f.result, "message": f.message}
            for f in ev.findings.values()
            if f.result != "pass"
        ],
    }


def provenance(draft: QuoteDraft, edits: list[dict[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {
        k: {"origin": "extracted", **s.model_dump()} for k, s in draft.sources.items()
    }
    for e in edits:
        out[e["path"]] = {**out.get(e["path"], {}), "origin": "edited", "by": e["by"],
                          "at": e["at"], "was": e.get("before")}  # fmt: skip
    return out


async def confirm(db: AsyncSession, case: Case, key: str, *, user: User) -> CaseQuote:
    q, doc, ext = await rows_for(db, case, key)
    if q.status != "review":
        raise IngestError("確認待ちの見積ではありません")
    draft = QuoteDraft.model_validate(ext.draft or {})
    quote = quote_of(q, doc, draft)
    if quote is None:
        raise IngestError("仕入先と明細（単価・数量・金額）を入れてから確定してください")
    if await db.get(Supplier, draft.supplier_code) is None:
        raise IngestError("仕入先マスタにない仕入先です")
    q.data = quote.model_dump(mode="json", exclude={"document"})
    q.supplier_code = quote.supplier
    q.provenance = provenance(draft, ext.edits or [])
    q.status, ext.status = "active", "confirmed"
    db.add(
        CaseEvent(case_id=case.id, actor_id=user.id, type="quote.confirmed",
                  data={"quote": key, "remaining_issues": len(draft.issues)})
    )  # fmt: skip
    await db.flush()
    return q


async def cancel(db: AsyncSession, case: Case, key: str, *, user: User) -> CaseQuote:
    q, _, _ = await rows_for(db, case, key)
    if q.status == "cancelled":
        raise IngestError("すでに取り消した見積です")
    before = q.status
    q.status = "cancelled"
    db.add(CaseEvent(case_id=case.id, actor_id=user.id, type="quote.cancelled",
                     data={"quote": key, "from": before}))  # fmt: skip
    await db.flush()
    return q


async def restore(db: AsyncSession, case: Case, key: str, *, user: User) -> CaseQuote:
    q, doc, _ = await rows_for(db, case, key)
    if q.status != "cancelled":
        raise IngestError("取り消していない見積です")
    if doc is not None and (
        dup := await db.scalar(
            select(CaseQuote.key)
            .join(QuoteDocument, QuoteDocument.id == CaseQuote.document_id)
            .where(CaseQuote.case_id == case.id, CaseQuote.status != "cancelled",
                   QuoteDocument.sha256 == doc.sha256, CaseQuote.key != key)
        )
    ):  # fmt: skip
        raise IngestError(f"同じ原本の見積 {dup} が入っているため戻せません（2 社に数えないため）")
    last = await db.scalar(
        select(CaseEvent.data).where(CaseEvent.case_id == case.id, CaseEvent.type == "quote.cancelled",
                                     CaseEvent.data["quote"].astext == key)
        .order_by(CaseEvent.id.desc()).limit(1)
    )  # fmt: skip
    q.status = (last or {}).get("from") or ("active" if q.data else "review")
    db.add(CaseEvent(case_id=case.id, actor_id=user.id, type="quote.restored", data={"quote": key}))
    await db.flush()
    return q


async def count_reading(db: AsyncSession, case: Case) -> int:
    return (
        await db.scalar(
            select(func.count()).select_from(CaseQuote)
            .where(CaseQuote.case_id == case.id, CaseQuote.status == "reading")
        )
    ) or 0  # fmt: skip
