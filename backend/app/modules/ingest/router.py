"""見積の取り込みの API（docs/m3_ingest.md §8）。"""

from __future__ import annotations

from datetime import date, datetime
from typing import Annotated, Any, Literal
from urllib.parse import quote as urlquote

from fastapi import APIRouter, BackgroundTasks, File, HTTPException, Response, UploadFile, status
from pydantic import BaseModel
from sqlalchemy import select

from app.core.config import get_settings
from app.ingest import service, storage
from app.ingest.normalize import QuoteDraft
from app.ingest.preprocess import MAX_BYTES, UnsupportedDocument, preprocess
from app.models import Case, CaseQuote, MailMessage, QuoteDocument, QuoteExtraction, Supplier, User
from app.modules.auth.deps import CurrentUser, Db
from app.modules.cases.router import visible_cases

router = APIRouter(prefix="/api", tags=["ingest"])

QuoteStatus = Literal["reading", "review", "active", "cancelled"]


class QuoteRowOut(BaseModel):
    key: str
    status: QuoteStatus
    supplier_code: str | None
    supplier_name: str | None
    document_id: int | None
    filename: str | None
    format: str | None
    received_at: datetime
    issues: int
    error: str | None
    source: str | None  # live / cache / replay / oracle / manual


class DocumentOut(BaseModel):
    id: int
    filename: str
    media_type: str
    format: str | None
    kind: Literal["text", "image", "unsupported"]
    size: int
    pages: int  # 画像として見せる枚数（スキャン）


class SourceOut(BaseModel):
    quote: str
    where: str
    verified: bool | None


class IssueOut(BaseModel):
    field: str
    kind: str
    message: str


class ExtractionMetaOut(BaseModel):
    source: str | None
    provider: str | None
    model: str | None
    model_version: str | None
    escalated: bool
    input_tokens: int
    output_tokens: int
    cost_jpy: float | None
    latency_ms: int


class PreviewFindingOut(BaseModel):
    rule_id: str
    result: str
    message: str


class PreviewOut(BaseModel):
    ready: bool
    reason: str | None = None
    total: int | None = None
    arrival: date | None = None
    findings: list[PreviewFindingOut] = []


class EditOut(BaseModel):
    path: str
    value: Any
    before: Any
    by: str
    at: str


class ExtractionOut(BaseModel):
    key: str
    status: QuoteStatus
    error: str | None
    document: DocumentOut
    draft: dict[str, Any]
    issues: list[IssueOut]
    sources: dict[str, SourceOut]
    edits: list[EditOut]
    meta: ExtractionMetaOut
    preview: PreviewOut
    can_edit: bool


class SegmentOut(BaseModel):
    loc: str
    text: str
    page: int | None
    bbox: tuple[float, float, float, float] | None


class DocumentViewOut(BaseModel):
    kind: Literal["text", "image", "unsupported"]
    format: str | None
    segments: list[SegmentOut]
    pages: int
    error: str | None = None


class EditIn(BaseModel):
    path: str
    value: Any


class EditsIn(BaseModel):
    edits: list[EditIn]


# ---- 権限 --------------------------------------------------------------------------


async def _case(db: Db, user: User, case_no: str) -> Case:
    case = await db.scalar(visible_cases(user).where(Case.case_no == case_no))
    if case is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "案件が見つかりません")
    loaded = await service.load_case(db, case_no)
    assert loaded is not None
    return loaded


def _can_edit(user: User, case: Case) -> bool:
    return user.role == "admin" or (user.role == "buyer" and case.buyer_id == user.id)


def _require_edit(user: User, case: Case) -> None:
    if not _can_edit(user, case):
        raise HTTPException(
            status.HTTP_403_FORBIDDEN, "この案件の見積を操作できるのは担当の購買担当です"
        )


async def _rows(db: Db, case: Case, key: str) -> tuple[CaseQuote, QuoteDocument, QuoteExtraction]:
    try:
        return await service.rows_for(db, case, key)
    except LookupError as e:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "見積が見つかりません") from e


async def _document(db: Db, user: User, document_id: int) -> QuoteDocument:
    doc = await db.get(QuoteDocument, document_id)
    if doc is None or await db.scalar(visible_cases(user).where(Case.id == doc.case_id)) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "原本が見つかりません")
    return doc


# ---- 出力 --------------------------------------------------------------------------


def _doc_out(doc: QuoteDocument) -> DocumentOut:
    try:
        view = preprocess(doc.filename, storage.load(doc.storage_path))
        kind: Literal["text", "image", "unsupported"] = view.kind
        pages = len(view.images)
    except UnsupportedDocument:
        kind, pages = "unsupported", 0
    return DocumentOut(id=doc.id, filename=doc.filename, media_type=doc.media_type,
                       format=doc.format, kind=kind, size=doc.size, pages=pages)  # fmt: skip


async def _extraction_out(db: Db, user: User, case: Case, key: str) -> ExtractionOut:
    q, doc, ext = await _rows(db, case, key)
    draft = QuoteDraft.model_validate(ext.draft or {})
    preview = (
        PreviewOut.model_validate(await service.preview(db, case, q, doc, draft))
        if q.status in ("review", "active")
        else PreviewOut(ready=False, reason="読み取り中です")
    )
    return ExtractionOut(
        key=q.key, status=q.status, error=ext.error, document=_doc_out(doc),  # type: ignore[arg-type]
        draft=draft.model_dump(mode="json", exclude={"sources", "issues"}),
        issues=[IssueOut.model_validate(i.model_dump()) for i in draft.issues],
        sources={k: SourceOut.model_validate(s.model_dump()) for k, s in draft.sources.items()},
        edits=[EditOut.model_validate(e) for e in ext.edits or []],
        meta=ExtractionMetaOut(
            source=ext.source, provider=ext.provider, model=ext.model, model_version=ext.model_version,
            escalated=ext.escalated, input_tokens=ext.input_tokens, output_tokens=ext.output_tokens,
            cost_jpy=float(ext.cost_jpy) if ext.cost_jpy is not None else None, latency_ms=ext.latency_ms,
        ),
        preview=preview,
        can_edit=_can_edit(user, case) and q.status == "review",
    )  # fmt: skip


# ---- 見積の一覧・原本の受け付け -------------------------------------------------------


@router.get("/cases/{case_no}/quotes", response_model=list[QuoteRowOut])
async def list_quotes(case_no: str, db: Db, user: CurrentUser) -> list[QuoteRowOut]:
    case = await _case(db, user, case_no)
    rows = (
        await db.execute(
            select(CaseQuote, QuoteDocument, QuoteExtraction, Supplier.name)
            .outerjoin(QuoteDocument, QuoteDocument.id == CaseQuote.document_id)
            .outerjoin(QuoteExtraction, QuoteExtraction.document_id == QuoteDocument.id)
            .outerjoin(Supplier, Supplier.code == CaseQuote.supplier_code)
            .where(CaseQuote.case_id == case.id)
            .order_by(CaseQuote.received_at, CaseQuote.id)
        )
    ).all()
    # 読み取りの前でも、メールで届いた見積は送り主の仕入先が分かる（一覧で「読み取り中…」だけにしない）
    sender: dict[str, str] = {}
    for m in (await db.scalars(
        select(MailMessage).where(MailMessage.case_id == case.id, MailMessage.direction == "in",
                                  MailMessage.supplier_code.is_not(None))
    )).all():  # fmt: skip
        for a in m.attachments or []:
            if a.get("quote") and m.supplier_code:
                sender[a["quote"]] = m.supplier_code
    names = dict((await db.execute(select(Supplier.code, Supplier.name))).all()) if sender else {}
    return [
        QuoteRowOut(
            key=q.key,
            status=q.status,  # type: ignore[arg-type]
            supplier_code=q.supplier_code,
            supplier_name=name or names.get(sender.get(q.key, "")),
            document_id=doc.id if doc else None,
            filename=doc.filename if doc else None,
            format=doc.format if doc else None,
            received_at=q.received_at,
            issues=len((ext.draft or {}).get("issues", [])) if ext and q.status == "review" else 0,
            error=ext.error if ext else None,
            source=ext.source if ext else None,
        )
        for q, doc, ext, name in rows
    ]


@router.post(
    "/cases/{case_no}/documents",
    response_model=list[QuoteRowOut],
    status_code=status.HTTP_202_ACCEPTED,
)
async def upload_documents(
    case_no: str,
    files: Annotated[list[UploadFile], File(description="見積の原本（複数可）")],
    background: BackgroundTasks,
    db: Db,
    user: CurrentUser,
) -> list[QuoteRowOut]:
    """原本を受け付けてすぐ返す。読み取りは裏で進める（一覧を問い合わせると状態が分かる）。"""
    case = await _case(db, user, case_no)
    _require_edit(user, case)
    if not files:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "ファイルを選んでください")
    payload = []
    for f in files:
        data = await f.read(MAX_BYTES + 1)
        if len(data) > MAX_BYTES:
            raise HTTPException(
                status.HTTP_413_CONTENT_TOO_LARGE, f"{f.filename} は 10 MB を超えています"
            )
        if dup := await service.duplicate_of(db, case, data):
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                f"{f.filename} は、すでに入っている見積 {dup} と同じ原本です（2 社に数えないよう受け付けません）",
            )
        payload.append((f.filename or "見積", data))
    quotes = await service.receive(db, case, payload, user=user)
    await db.commit()
    settings = get_settings()
    for q in quotes:
        background.add_task(service.read_in_background, case.case_no, q.key, settings)
    keys = {q.key for q in quotes}
    return [r for r in await list_quotes(case_no, db, user) if r.key in keys]


# ---- 確認・修正・確定 ----------------------------------------------------------------


@router.get("/cases/{case_no}/quotes/{key}/extraction", response_model=ExtractionOut)
async def get_extraction(case_no: str, key: str, db: Db, user: CurrentUser) -> ExtractionOut:
    case = await _case(db, user, case_no)
    return await _extraction_out(db, user, case, key)


@router.patch("/cases/{case_no}/quotes/{key}", response_model=ExtractionOut)
async def edit_quote(
    case_no: str, key: str, body: EditsIn, db: Db, user: CurrentUser
) -> ExtractionOut:
    """確認中の見積の値を直す。直した後の総調達コストと判定をその場で返す。"""
    case = await _case(db, user, case_no)
    _require_edit(user, case)
    q, _, ext = await _rows(db, case, key)
    if q.status != "review":
        raise HTTPException(status.HTTP_409_CONFLICT, "確認待ちの見積だけを直せます")
    try:
        draft = service.apply_edits(ext, [e.model_dump() for e in body.edits], user=user)
    except (ValueError, KeyError, IndexError, TypeError) as e:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, f"直せない値です：{e}") from e
    if draft.supplier_code and await db.get(Supplier, draft.supplier_code) is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "仕入先マスタにない仕入先です")
    q.supplier_code = draft.supplier_code
    await db.commit()
    return await _extraction_out(db, user, case, key)


async def _act(case_no: str, key: str, db: Db, user: CurrentUser, action: Any) -> ExtractionOut:
    case = await _case(db, user, case_no)
    _require_edit(user, case)
    await _rows(db, case, key)
    try:
        await action(db, case, key, user=user)
    except service.IngestError as e:
        raise HTTPException(status.HTTP_409_CONFLICT, str(e)) from e
    await db.commit()
    return await _extraction_out(db, user, case, key)


@router.post("/cases/{case_no}/quotes/{key}/confirm", response_model=ExtractionOut)
async def confirm_quote(case_no: str, key: str, db: Db, user: CurrentUser) -> ExtractionOut:
    """確認済みにして比較に入れる。"""
    return await _act(case_no, key, db, user, service.confirm)


@router.post("/cases/{case_no}/quotes/{key}/cancel", response_model=ExtractionOut)
async def cancel_quote(case_no: str, key: str, db: Db, user: CurrentUser) -> ExtractionOut:
    return await _act(case_no, key, db, user, service.cancel)


@router.post("/cases/{case_no}/quotes/{key}/restore", response_model=ExtractionOut)
async def restore_quote(case_no: str, key: str, db: Db, user: CurrentUser) -> ExtractionOut:
    return await _act(case_no, key, db, user, service.restore)


# ---- 原本 --------------------------------------------------------------------------


@router.get("/documents/{document_id}/file", response_class=Response)
async def document_file(document_id: int, db: Db, user: CurrentUser) -> Response:
    doc = await _document(db, user, document_id)
    return Response(
        storage.load(doc.storage_path),
        media_type=doc.media_type,
        headers={
            "Content-Disposition": f"inline; filename*=UTF-8''{urlquote(doc.filename)}",
            "X-Content-Type-Options": "nosniff",
            # 原本の HTML は、画面の中で開いてもスクリプトを動かさない
            "Content-Security-Policy": "sandbox; default-src 'none'; img-src data:; style-src 'unsafe-inline'",
        },
    )


@router.get("/documents/{document_id}/view", response_model=DocumentViewOut)
async def document_view(document_id: int, db: Db, user: CurrentUser) -> DocumentViewOut:
    """前処理したテキストと位置（確認画面で、出所をハイライトするため）。"""
    doc = await _document(db, user, document_id)
    try:
        view = preprocess(doc.filename, storage.load(doc.storage_path))
    except UnsupportedDocument as e:
        return DocumentViewOut(kind="unsupported", format=None, segments=[], pages=0, error=str(e))
    return DocumentViewOut(
        kind=view.kind, format=view.format, pages=len(view.images),
        segments=[SegmentOut(loc=s.loc, text=s.text, page=s.page, bbox=s.bbox) for s in view.segments],
    )  # fmt: skip


@router.get("/documents/{document_id}/pages/{n}", response_class=Response)
async def document_page(document_id: int, n: int, db: Db, user: CurrentUser) -> Response:
    """スキャンの原本の n 枚目（1 から）を JPEG で。"""
    doc = await _document(db, user, document_id)
    try:
        images = preprocess(doc.filename, storage.load(doc.storage_path)).images
    except UnsupportedDocument as e:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(e)) from e
    if not 1 <= n <= len(images):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "そのページはありません")
    return Response(images[n - 1], media_type="image/jpeg")
