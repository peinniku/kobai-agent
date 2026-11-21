"""メールの受信・振り分け・案件のメール（docs/m5_mail.md §4・§7）。

- POST /api/mail/webhook   Mailpit の新着の知らせ（合言葉付き）。原文を取って取り込む
- POST /api/mail/fetch     今すぐ受信（Webhook が届かなかったときの取り直し）
- GET  /api/mail/unrouted  振り分け待ちの受信
- POST /api/mail/{id}/assign  振り分け待ちを案件に入れる（見積として読み取るかも選ぶ）
- GET  /api/cases/{no}/mails  案件の送受信の流れ
- GET  /api/cases/{no}/rfq         見積依頼：候補・必要社数・依頼済みの状況
- POST /api/cases/{no}/rfq/drafts  依頼メールの下書き（定型文）
- POST /api/cases/{no}/rfq/send    依頼メールを送る（案件は見積回収中へ）
"""

from __future__ import annotations

import asyncio
import logging
from datetime import date, datetime
from functools import cache
from typing import Any

import httpx
from fastapi import APIRouter, BackgroundTasks, HTTPException, Request, Response, status
from pydantic import BaseModel
from sqlalchemy import select

from app.core import clock
from app.core.config import get_settings
from app.core.db import get_sessionmaker
from app.docgen.base import romaji
from app.domain.loader import World, load_world
from app.ingest import service as ingest
from app.ingest.service import load_case
from app.mail import inquiry, intake, rfq
from app.mail.mailpit import Mailpit, summary_of
from app.models import (
    Case,
    CaseEvent,
    CaseQuote,
    Category,
    Inquiry,
    MailMessage,
    Rfq,
    Supplier,
    User,
)
from app.modules.auth.deps import CurrentUser, Db
from app.modules.cases.router import visible_cases

router = APIRouter(prefix="/api", tags=["mail"])
log = logging.getLogger("kobai.mail")


class MailOut(BaseModel):
    id: int
    direction: str
    kind: str
    status: str
    case_no: str | None
    supplier_code: str | None
    supplier_name: str | None
    from_addr: str
    to_addr: str
    subject: str
    body: str
    attachments: list[dict[str, Any]]
    reply_to_id: int | None
    at: datetime | None


class AssignIn(BaseModel):
    case_no: str
    as_quote: bool = True


class FetchOut(BaseModel):
    received: int


def _may_handle_mail(user: User) -> None:
    if user.role not in ("buyer", "admin"):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "この操作の権限がありません")


async def _out(db: Db, mails: list[MailMessage]) -> list[MailOut]:
    cases = {c.id: c.case_no for c in (await db.scalars(select(Case))).all()}
    names = {s.code: s.name for s in (await db.scalars(select(Supplier))).all()}
    return [
        MailOut(
            id=m.id,
            direction=m.direction,
            kind=m.kind,
            status=m.status,
            case_no=cases.get(m.case_id) if m.case_id else None,
            supplier_code=m.supplier_code,
            supplier_name=names.get(m.supplier_code or ""),
            from_addr=m.from_addr,
            to_addr=m.to_addr,
            subject=m.subject,
            body=m.body,
            attachments=m.attachments,
            reply_to_id=m.reply_to_id,
            at=m.sent_at or m.created_at,
        )
        for m in mails
    ]


RESYNC_SECONDS = 3.0  # Webhook の後、もう一度見るまでの秒数
_sync_lock = asyncio.Lock()  # 同じメールを 2 か所から同時に取り込まないように


async def _sync() -> list[intake.Received]:
    """Mailpit の最近のメールのうち、まだ取り込んでいないものを取り込む。"""
    settings = get_settings()
    mp = Mailpit(settings)
    async with _sync_lock:
        recent = await mp.recent()
        got = []
        async with get_sessionmaker()() as db:
            known = set((await db.scalars(select(MailMessage.message_id))).all())
            for s in recent:
                mid = f"<{s.message_id.strip('<>')}>"
                if (
                    not s.message_id
                    or mid in known
                    or s.from_addr.lower().endswith("@" + settings.mail_domain)
                ):
                    continue
                if r := await intake.intake(
                    db, await mp.raw(s.id), settings=settings, mailpit_id=s.id
                ):
                    got.append(r)
            await db.commit()
            cases = {c.id: c.case_no for c in (await db.scalars(select(Case))).all()}
    for r in got:
        r.case_no = cases.get(r.mail.case_id) if r.mail.case_id else None
    return got


async def _read(got: list[intake.Received]) -> None:
    """取り込んだ後の重い処理（AI）：見積の読み取りと、照会の回答の読み取り。"""
    settings = get_settings()
    for r in got:
        if r.case_no:
            for key in r.quote_keys:
                await ingest.read_in_background(r.case_no, key, settings)
            if r.answer_to:
                await _read_answer(r.case_no, r.mail.id, r.answer_to)


async def _read_answer(case_no: str, mail_id: int, parent_id: int) -> None:
    async with get_sessionmaker()() as db:
        try:
            case = await load_case(db, case_no)
            mail, parent = await db.get(MailMessage, mail_id), await db.get(MailMessage, parent_id)
            assert case is not None and mail is not None and parent is not None
            await inquiry.received(db, case, mail, parent, settings=get_settings())
            await db.commit()
        except Exception:
            log.exception("照会の回答の処理に失敗 %s", mail_id)
            await db.rollback()


async def _sync_and_read(delay: float = 0) -> None:
    """Webhook の後：取り込んで読み取る。Mailpit は続けて届いたメールの知らせをまとめることがあるので、
    少し待ってもう一度見る。"""
    if delay:
        await asyncio.sleep(delay)
    try:
        await _read(await _sync())
    except httpx.HTTPError:
        log.warning("Mailpit につながらず、受信できませんでした")


@router.post("/mail/webhook", status_code=status.HTTP_204_NO_CONTENT)
async def webhook(request: Request, background: BackgroundTasks, token: str = "") -> Response:
    """Mailpit の新着の知らせ。知らせは取りこぼされうるので、ID ではなく「まだ取り込んでいないもの全部」を取る。"""
    settings = get_settings()
    if settings.mail_webhook_token and token != settings.mail_webhook_token:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "合言葉が違います")
    s = summary_of(await request.json())
    if s.from_addr.lower().endswith("@" + settings.mail_domain):
        return Response(status_code=status.HTTP_204_NO_CONTENT)  # こちらから送ったもの
    background.add_task(_sync_and_read)
    background.add_task(_sync_and_read, RESYNC_SECONDS)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/mail/fetch", response_model=FetchOut)
async def fetch(user: CurrentUser, background: BackgroundTasks) -> FetchOut:
    """今すぐ受信：Webhook が届かなかったときの取り直し。"""
    _may_handle_mail(user)
    try:
        got = await _sync()
    except httpx.HTTPError as e:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, "メールサーバにつながりません"
        ) from e
    background.add_task(_read, got)
    return FetchOut(received=len(got))


@router.get("/mail/unrouted", response_model=list[MailOut])
async def unrouted(db: Db, user: CurrentUser) -> list[MailOut]:
    _may_handle_mail(user)
    mails = (
        await db.scalars(
            select(MailMessage)
            .where(MailMessage.status == "unrouted")
            .order_by(MailMessage.created_at.desc())
        )
    ).all()
    return await _out(db, list(mails))


@router.post("/mail/{mail_id}/assign", response_model=MailOut)
async def assign(
    mail_id: int, body: AssignIn, db: Db, user: CurrentUser, background: BackgroundTasks
) -> MailOut:
    _may_handle_mail(user)
    mail = await db.get(MailMessage, mail_id)
    if mail is None or mail.status != "unrouted":
        raise HTTPException(status.HTTP_409_CONFLICT, "振り分け待ちのメールではありません")
    case = await load_case(db, body.case_no)
    if case is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "案件が見つかりません")
    got = await intake.assign(db, mail, case, as_quote=body.as_quote)
    await db.commit()
    got.case_no = case.case_no
    background.add_task(_read, [got])
    return (await _out(db, [mail]))[0]


@router.get("/cases/{case_no}/mails", response_model=list[MailOut])
async def case_mails(case_no: str, db: Db, user: CurrentUser) -> list[MailOut]:
    case = await db.scalar(visible_cases(user).where(Case.case_no == case_no))
    if case is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "案件が見つかりません")
    mails = (
        await db.scalars(
            select(MailMessage)
            .where(MailMessage.case_id == case.id, MailMessage.status != "draft")
            .order_by(MailMessage.created_at)
        )
    ).all()
    return await _out(db, list(mails))


# ---- 見積依頼（§3） ---------------------------------------------------------------


@cache
def _world() -> World:
    return load_world()


def _names(case: Case, buyer: User) -> rfq.Names:
    w = _world()
    person = next((p for p in w.company.users if p.login == buyer.login), None)
    product = next((p for p in w.catalog.products if p.code == case.product_code), None)
    buyer_en = None
    if person:
        family, given = person.kana.split()[:2]
        buyer_en = f"{romaji(given)} {romaji(family)}"
    return rfq.Names(
        company=w.company.company.name, company_en=w.company.company.name_en,
        buyer_en=buyer_en, item_en=product.name_en if product else None,
    )  # fmt: skip


class CandidateOut(BaseModel):
    code: str
    name: str
    quoted: bool  # この案件にすでに見積がある（取り込み済み・読み取り中・確認待ち）
    rank: str
    on_time_rate: int
    note: str | None
    language: str
    contact_name: str
    contact_email: str


class RfqRowOut(BaseModel):
    supplier_code: str
    supplier_name: str
    mail_id: int
    sent_at: datetime
    due_on: date
    answered_at: datetime | None
    declined: bool
    reminded: bool = False  # 期限切れで催促した


class RfqStateOut(BaseModel):
    category_name: str
    estimate: int
    needed: int
    due_on: date
    candidates: list[CandidateOut]
    requests: list[RfqRowOut]
    can_send: bool


class DraftsIn(BaseModel):
    suppliers: list[str]
    due_on: date | None = None


class DraftOut(BaseModel):
    supplier_code: str
    supplier_name: str
    to_name: str
    to_addr: str
    subject: str
    body: str
    language: str


class SendMailIn(BaseModel):
    supplier_code: str
    subject: str
    body: str


class SendIn(BaseModel):
    due_on: date
    mails: list[SendMailIn]


async def _visible(db: Db, user: User, case_no: str) -> Case:
    case = await db.scalar(visible_cases(user).where(Case.case_no == case_no))
    if case is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "案件が見つかりません")
    await db.refresh(case, ["requirements"])
    return case


def _may_request(user: User, case: Case) -> bool:
    return user.role == "admin" or (user.role == "buyer" and case.buyer_id == user.id)


async def _rfq_state(db: Db, user: User, case: Case) -> RfqStateOut:
    sups = {s.code: s for s in (await db.scalars(select(Supplier))).all()}
    rows = (await db.scalars(select(Rfq).where(Rfq.case_id == case.id).order_by(Rfq.id))).all()
    reminded = {
        code
        for ev in (await db.scalars(
            select(CaseEvent).where(CaseEvent.case_id == case.id, CaseEvent.type == "rfq.reminded")
        )).all()
        for code in ev.data.get("suppliers", [])
    }  # fmt: skip
    category = await db.get(Category, case.category_code)
    quoted = set(
        (
            await db.scalars(
                select(CaseQuote.supplier_code).where(
                    CaseQuote.case_id == case.id, CaseQuote.status != "cancelled"
                )
            )
        ).all()
    )
    return RfqStateOut(
        category_name=category.name if category else case.category_code,
        estimate=rfq.estimate(case), needed=rfq.needed(case), due_on=rfq.default_due(case),
        candidates=[
            CandidateOut(
                code=c.supplier.code, name=c.supplier.name, quoted=c.supplier.code in quoted,
                rank=c.supplier.rank,
                on_time_rate=c.supplier.on_time_rate, note=c.note,
                language="en" if sups[c.supplier.code].quote_format == "mail_body_en" else "ja",
                contact_name=sups[c.supplier.code].contact_name,
                contact_email=sups[c.supplier.code].contact_email,
            )
            for c in await rfq.candidates(db, case)
        ],
        requests=[
            RfqRowOut(
                supplier_code=r.supplier_code, supplier_name=sups[r.supplier_code].name,
                mail_id=r.mail_id, sent_at=r.sent_at, due_on=r.due_on,
                answered_at=r.answered_at, declined=r.declined, reminded=r.supplier_code in reminded,
            )
            for r in rows
        ],
        can_send=_may_request(user, case),
    )  # fmt: skip


@router.get("/cases/{case_no}/rfq", response_model=RfqStateOut)
async def rfq_state(case_no: str, db: Db, user: CurrentUser) -> RfqStateOut:
    return await _rfq_state(db, user, await _visible(db, user, case_no))


@router.post("/cases/{case_no}/rfq/drafts", response_model=list[DraftOut])
async def rfq_drafts(case_no: str, body: DraftsIn, db: Db, user: CurrentUser) -> list[DraftOut]:
    case = await _visible(db, user, case_no)
    if not _may_request(user, case):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "この案件の担当者だけが依頼できます")
    allowed = {c.supplier.code for c in await rfq.candidates(db, case)}
    if unknown := [c for c in body.suppliers if c not in allowed]:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, f"依頼できない仕入先です：{', '.join(unknown)}"
        )
    sups = {s.code: s for s in (await db.scalars(select(Supplier))).all()}
    due = body.due_on or rfq.default_due(case)
    out = []
    for code in body.suppliers:
        d = rfq.draft(case, sups[code], user, due, _names(case, user))
        out.append(DraftOut(
            supplier_code=code, supplier_name=sups[code].name, to_name=d.to_name,
            to_addr=d.to_addr, subject=d.subject, body=d.body, language=d.language,
        ))  # fmt: skip
    return out


@router.post("/cases/{case_no}/rfq/send", response_model=RfqStateOut)
async def rfq_send(case_no: str, body: SendIn, db: Db, user: CurrentUser) -> RfqStateOut:
    case = await _visible(db, user, case_no)
    if not _may_request(user, case):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "この案件の担当者だけが依頼できます")
    if not body.mails:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "送るメールがありません")
    allowed = {c.supplier.code for c in await rfq.candidates(db, case)}
    codes = [m.supplier_code for m in body.mails]
    if len(set(codes)) != len(codes) or any(c not in allowed for c in codes):
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "依頼できない仕入先が含まれています"
        )
    if any(not m.subject.strip() or not m.body.strip() for m in body.mails):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "件名と本文を入れてください")
    if body.due_on < clock.today():
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "回答期限が過去の日付です")
    try:
        await rfq.send(
            db, case, user, [rfq.Sending(m.supplier_code, m.subject, m.body) for m in body.mails],
            body.due_on, settings=get_settings(), company=_names(case, user).company,
        )  # fmt: skip
    except OSError as e:
        await db.commit()  # 送れた分は残す
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, "メールサーバにつながらず、送れませんでした"
        ) from e
    await db.commit()
    return await _rfq_state(db, user, case)


class RemindIn(BaseModel):
    due_on: date


@router.post("/cases/{case_no}/rfq/remind", response_model=RfqStateOut)
async def rfq_remind(case_no: str, body: RemindIn, db: Db, user: CurrentUser) -> RfqStateOut:
    """回答期限を過ぎて回答のない仕入先に、催促を送る。"""
    case = await _visible(db, user, case_no)
    if not _may_request(user, case):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "この案件の担当者だけが催促できます")
    if body.due_on <= clock.today():
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "新しい回答期限は明日以降にしてください"
        )
    rows = list((await db.scalars(
        select(Rfq).where(Rfq.case_id == case.id, Rfq.answered_at.is_(None), Rfq.declined.is_(False),
                          Rfq.due_on < clock.today())
    )).all())  # fmt: skip
    if not rows:
        raise HTTPException(status.HTTP_409_CONFLICT, "期限を過ぎた依頼はありません")
    try:
        await rfq.remind(db, case, user, rows, body.due_on, settings=get_settings(),
                         company=_names(case, user).company)  # fmt: skip
    except OSError as e:
        await db.commit()
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, "メールサーバにつながらず、送れませんでした"
        ) from e
    await db.commit()
    return await _rfq_state(db, user, case)


# ---- 照会（§5） ---------------------------------------------------------------------


class NeedOut(BaseModel):
    quote_key: str
    supplier_code: str
    supplier_name: str
    kind: str
    fields: list[str]
    labels: list[str]


class AppliedOut(BaseModel):
    path: str
    label: str
    quote: str


class UnclearOut(BaseModel):
    field: str
    quote: str
    why: str


class InquiryOut(BaseModel):
    id: int
    quote_key: str
    supplier_code: str
    supplier_name: str
    kind: str
    fields: list[str]
    status: str
    sent_at: datetime
    answered_at: datetime | None
    applied: list[AppliedOut]
    unclear: list[UnclearOut]


class InquiryStateOut(BaseModel):
    needs: list[NeedOut]
    inquiries: list[InquiryOut]
    can_send: bool


class InquiryDraftsIn(BaseModel):
    quote_keys: list[str] | None = None  # 省略すると照会が要る見積すべて


class InquiryDraftOut(BaseModel):
    quote_key: str
    supplier_code: str
    supplier_name: str
    kind: str
    fields: list[str]
    to_name: str
    to_addr: str
    subject: str
    body: str
    language: str


class InquirySendMailIn(BaseModel):
    quote_key: str
    subject: str
    body: str


class InquirySendIn(BaseModel):
    mails: list[InquirySendMailIn]


async def _inquiry_state(db: Db, user: User, case: Case) -> InquiryStateOut:
    names = {s.code: s.name for s in (await db.scalars(select(Supplier))).all()}
    rows = (
        await db.scalars(select(Inquiry).where(Inquiry.case_id == case.id).order_by(Inquiry.id))
    ).all()
    return InquiryStateOut(
        needs=[
            NeedOut(quote_key=n.quote_key, supplier_code=n.supplier_code,
                    supplier_name=names.get(n.supplier_code, n.supplier_code), kind=n.kind,
                    fields=n.fields, labels=n.labels)
            for n in await inquiry.needs(db, case)
        ],
        inquiries=[
            InquiryOut(
                id=r.id, quote_key=r.quote_key, supplier_code=r.supplier_code,
                supplier_name=names.get(r.supplier_code, r.supplier_code), kind=r.kind,
                fields=r.fields, status=r.status, sent_at=r.sent_at, answered_at=r.answered_at,
                applied=[AppliedOut(path=a["path"], label=a["label"], quote=a["quote"])
                         for a in (r.result or {}).get("applied", [])],
                unclear=[UnclearOut(**u) for u in (r.result or {}).get("unclear", [])],
            )
            for r in rows
        ],
        can_send=_may_request(user, case),
    )  # fmt: skip


@router.get("/cases/{case_no}/inquiries", response_model=InquiryStateOut)
async def inquiry_state(case_no: str, db: Db, user: CurrentUser) -> InquiryStateOut:
    return await _inquiry_state(db, user, await _visible(db, user, case_no))


@router.post("/cases/{case_no}/inquiries/drafts", response_model=list[InquiryDraftOut])
async def inquiry_drafts(
    case_no: str, body: InquiryDraftsIn, db: Db, user: CurrentUser
) -> list[InquiryDraftOut]:
    case = await _visible(db, user, case_no)
    if not _may_request(user, case):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "この案件の担当者だけが照会できます")
    needs = [
        n for n in await inquiry.needs(db, case)
        if body.quote_keys is None or n.quote_key in body.quote_keys
    ]  # fmt: skip
    sups = {s.code: s for s in (await db.scalars(select(Supplier))).all()}
    quotes = {
        q.key: q.data or {}
        for q in (await db.scalars(select(CaseQuote).where(CaseQuote.case_id == case.id))).all()
    }
    out = []
    for n in needs:
        d = inquiry.draft(
            case, n, quotes[n.quote_key], sups[n.supplier_code], user, _names(case, user)
        )
        out.append(InquiryDraftOut(
            quote_key=d.quote_key, supplier_code=d.supplier_code,
            supplier_name=sups[d.supplier_code].name, kind=d.kind, fields=d.fields,
            to_name=d.to_name, to_addr=d.to_addr, subject=d.subject, body=d.body,
            language=d.language,
        ))  # fmt: skip
    return out


@router.post("/cases/{case_no}/inquiries/send", response_model=InquiryStateOut)
async def inquiry_send(
    case_no: str, body: InquirySendIn, db: Db, user: CurrentUser
) -> InquiryStateOut:
    case = await _visible(db, user, case_no)
    if not _may_request(user, case):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "この案件の担当者だけが照会できます")
    needs = {n.quote_key: n for n in await inquiry.needs(db, case)}
    if not body.mails or any(m.quote_key not in needs for m in body.mails):
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "照会の要らない見積が含まれています"
        )
    if any(not m.subject.strip() or not m.body.strip() for m in body.mails):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "件名と本文を入れてください")
    sending = [
        inquiry.Sending(m.quote_key, needs[m.quote_key].supplier_code, needs[m.quote_key].kind,
                        needs[m.quote_key].fields, m.subject, m.body)
        for m in body.mails
    ]  # fmt: skip
    try:
        await inquiry.send(db, case, user, sending, settings=get_settings(),
                           company=_names(case, user).company)  # fmt: skip
    except OSError as e:
        await db.commit()
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, "メールサーバにつながらず、送れませんでした"
        ) from e
    await db.commit()
    return await _inquiry_state(db, user, case)


@router.post("/cases/{case_no}/inquiries/{inquiry_id}/undo", response_model=InquiryStateOut)
async def inquiry_undo(case_no: str, inquiry_id: int, db: Db, user: CurrentUser) -> InquiryStateOut:
    case = await _visible(db, user, case_no)
    if not _may_request(user, case):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "この案件の担当者だけが取り消せます")
    inq = await db.get(Inquiry, inquiry_id)
    if inq is None or inq.case_id != case.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "照会が見つかりません")
    try:
        await inquiry.undo(db, case, inq, user=user)
    except ValueError as e:
        raise HTTPException(status.HTTP_409_CONFLICT, str(e)) from e
    await db.commit()
    return await _inquiry_state(db, user, case)
