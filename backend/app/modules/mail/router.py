"""メールの受信・振り分け・案件のメール（docs/m5_mail.md §4・§7）。

- POST /api/mail/webhook   Mailpit の新着の知らせ（合言葉付き）。原文を取って取り込む
- POST /api/mail/fetch     今すぐ受信（Webhook が届かなかったときの取り直し）
- GET  /api/mail/unrouted  振り分け待ちの受信
- POST /api/mail/{id}/assign  振り分け待ちを案件に入れる（見積として読み取るかも選ぶ）
- GET  /api/cases/{no}/mails  案件の送受信の流れ
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

import httpx
from fastapi import APIRouter, BackgroundTasks, HTTPException, Request, Response, status
from pydantic import BaseModel
from sqlalchemy import select

from app.core.config import get_settings
from app.core.db import get_sessionmaker
from app.ingest import service as ingest
from app.ingest.service import load_case
from app.mail import intake
from app.mail.mailpit import Mailpit, summary_of
from app.models import Case, MailMessage, Supplier, User
from app.modules.auth.deps import CurrentUser, Db
from app.modules.cases.router import visible_cases

router = APIRouter(prefix="/api", tags=["mail"])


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


async def _take(mailpit_ids: list[str]) -> list[intake.Received]:
    """Mailpit の ID ごとに原文を取り、取り込む。読み取りは呼び出し側で裏にかける。"""
    settings = get_settings()
    mp = Mailpit(settings)
    got = []
    async with get_sessionmaker()() as db:
        for mid in mailpit_ids:
            raw = await mp.raw(mid)
            if r := await intake.intake(db, raw, settings=settings, mailpit_id=mid):
                got.append(r)
        await db.commit()
        return got


def _read_later(
    background: BackgroundTasks, got: list[intake.Received], cases: dict[int, str]
) -> None:
    settings = get_settings()
    for r in got:
        if r.mail.case_id and r.quote_keys:
            for key in r.quote_keys:
                background.add_task(ingest.read_in_background, cases[r.mail.case_id], key, settings)


async def _case_nos() -> dict[int, str]:
    async with get_sessionmaker()() as db:
        return {c.id: c.case_no for c in (await db.scalars(select(Case))).all()}


@router.post("/mail/webhook", status_code=status.HTTP_204_NO_CONTENT)
async def webhook(request: Request, background: BackgroundTasks, token: str = "") -> Response:
    """Mailpit の新着の知らせ。本文はメールの要約（ID・Message-ID・差出人）。"""
    settings = get_settings()
    if settings.mail_webhook_token and token != settings.mail_webhook_token:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "合言葉が違います")
    s = summary_of(await request.json())
    if not s.id or s.from_addr.lower().endswith("@" + settings.mail_domain):
        return Response(status_code=status.HTTP_204_NO_CONTENT)
    got = await _take([s.id])
    _read_later(background, got, await _case_nos())
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/mail/fetch", response_model=FetchOut)
async def fetch(user: CurrentUser, background: BackgroundTasks) -> FetchOut:
    """今すぐ受信：Mailpit の最近のメールのうち、まだ取り込んでいないものを取り込む。"""
    _may_handle_mail(user)
    settings = get_settings()
    try:
        recent = await Mailpit(settings).recent()
    except httpx.HTTPError as e:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, "メールサーバにつながりません"
        ) from e
    async with get_sessionmaker()() as db:
        known = set((await db.scalars(select(MailMessage.message_id))).all())
    todo = [
        s.id for s in recent
        if s.message_id and f"<{s.message_id.strip('<>')}>" not in known and s.message_id not in known
        and not s.from_addr.lower().endswith("@" + settings.mail_domain)
    ]  # fmt: skip
    got = await _take(todo)
    _read_later(background, got, await _case_nos())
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
    _read_later(background, [got], {case.id: case.case_no})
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
