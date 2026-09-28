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
from app.mail import intake, rfq
from app.mail.mailpit import Mailpit, summary_of
from app.models import Case, Category, MailMessage, Rfq, Supplier, User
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
    settings = get_settings()
    for r in got:
        if r.case_no:
            for key in r.quote_keys:
                await ingest.read_in_background(r.case_no, key, settings)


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
    category = await db.get(Category, case.category_code)
    return RfqStateOut(
        category_name=category.name if category else case.category_code,
        estimate=rfq.estimate(case), needed=rfq.needed(case), due_on=rfq.default_due(case),
        candidates=[
            CandidateOut(
                code=c.supplier.code, name=c.supplier.name, rank=c.supplier.rank,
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
                answered_at=r.answered_at, declined=r.declined,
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
