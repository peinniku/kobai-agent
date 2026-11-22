"""受信したメールを案件に振り分けて取り込む（docs/m5_mail.md §4）。

振り分けはコードで決める（AI に推測させない）：
  1. In-Reply-To／References が、こちらから送った依頼・照会の Message-ID に当たる
  2. 件名の [REQ-2026-0541]（と差出人の仕入先）
  3. どちらもなければ「振り分け待ち」。人が案件を選ぶ
見積の返信は、添付を 1 通ずつ（添付がなければメールそのものを）原本として M3 の読み取りにかける。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import UTC, datetime
from email import message_from_bytes, policy
from email.message import EmailMessage
from email.utils import parseaddr, parsedate_to_datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.ingest import service as ingest
from app.ingest import storage
from app.ingest.demo_link import demo_fixture
from app.mail import rfq
from app.models import Case, CaseEvent, MailMessage, Notification, Supplier, User

CASE_TAG = re.compile(r"\[(REQ-\d{4}-\d{4})\]")
# 見積依頼への辞退の返信（添付がなく、本文にこれらの語がある）
DECLINE = re.compile(r"辞退|見送らせ|お受けいたしかね|decline", re.IGNORECASE)


@dataclass
class Received:
    mail: MailMessage
    quote_keys: list[str] = field(default_factory=list)  # 読み取りにかける見積
    case_no: str | None = None
    answer_to: int | None = None  # 照会への返信なら、その照会メールの ID（回答は後で AI が読む）


def parse(raw: bytes) -> EmailMessage:
    msg = message_from_bytes(raw, policy=policy.default)
    assert isinstance(msg, EmailMessage)
    return msg


def body_of(msg: EmailMessage) -> str:
    part = msg.get_body(preferencelist=("plain", "html"))
    return str(part.get_content()).strip() if part is not None else ""


def attachments_of(msg: EmailMessage) -> list[tuple[str, bytes]]:
    out = []
    for part in msg.iter_attachments():
        data = part.get_payload(decode=True)
        if isinstance(data, bytes) and data:
            out.append((part.get_filename() or "添付", data))
    return out


def _ids(value: str | None) -> list[str]:
    return re.findall(r"<[^>]+>", value or "")


async def _route(
    db: AsyncSession, msg: EmailMessage, from_addr: str
) -> tuple[Case | None, str | None, MailMessage | None]:
    """（案件, 仕入先コード, 返信のもとの送信メール）"""
    refs = _ids(msg["In-Reply-To"]) + _ids(msg["References"])
    if refs:
        parent = await db.scalar(
            select(MailMessage).where(
                MailMessage.direction == "out", MailMessage.message_id.in_(refs)
            )
        )
        if parent is not None and parent.case_id is not None:
            return await db.get(Case, parent.case_id), parent.supplier_code, parent
    supplier = await db.scalar(select(Supplier).where(Supplier.contact_email == from_addr))
    if m := CASE_TAG.search(str(msg["Subject"] or "")):
        case = await db.scalar(select(Case).where(Case.case_no == m.group(1)))
        if case is not None:
            return case, supplier.code if supplier else None, None
    return None, supplier.code if supplier else None, None


async def intake(
    db: AsyncSession, raw: bytes, *, settings: Settings, mailpit_id: str | None = None
) -> Received | None:
    """1 通を取り込む。自社から送ったメール・取り込み済みのメールは None。"""
    msg = parse(raw)
    message_id = str(msg["Message-ID"] or "").strip() or None
    from_addr = parseaddr(str(msg["From"] or ""))[1].lower()
    if from_addr.endswith("@" + settings.mail_domain):
        return None  # こちらから送ったもの（Mailpit には送信も残る）
    if message_id and await db.scalar(
        select(MailMessage.id).where(MailMessage.message_id == message_id)
    ):
        return None
    case, supplier_code, parent = await _route(db, msg, from_addr)
    atts = attachments_of(msg)
    body = body_of(msg)
    declined = (
        parent is not None and parent.kind == "rfq" and not atts and bool(DECLINE.search(body))
    )
    kind = (
        "other" if declined
        else "answer" if parent is not None and parent.kind == "inquiry" and not atts
        else "quote" if (parent is not None and parent.kind in ("rfq", "inquiry")) or (case is not None and atts)
        else "other"
    )  # fmt: skip
    rel, _ = storage.save(raw, f"{message_id or 'mail'}.eml")
    try:
        received_at = parsedate_to_datetime(str(msg["Date"]))
    except (TypeError, ValueError):
        received_at = datetime.now(UTC)
    mail = MailMessage(
        direction="in", kind=kind, status="unrouted" if case is None else "noted",
        case_id=case.id if case else None, supplier_code=supplier_code,
        reply_to_id=parent.id if parent else None,
        from_addr=from_addr, to_addr=parseaddr(str(msg["To"] or ""))[1],
        subject=str(msg["Subject"] or ""), body=body, message_id=message_id,
        in_reply_to=str(msg["In-Reply-To"] or "") or None, references=str(msg["References"] or "") or None,
        attachments=[{"filename": n, "size": len(d)} for n, d in atts],
        raw_path=rel, mailpit_id=mailpit_id, sent_at=received_at,
    )  # fmt: skip
    db.add(mail)
    await db.flush()
    out = Received(mail)
    if case is None:
        # どの案件か分からないメール：購買担当全員に知らせる（人が案件を選ぶ）
        for uid in (await db.scalars(select(User.id).where(User.role == "buyer"))).all():
            db.add(Notification(user_id=uid, kind="mail.unrouted", tone="action",
                                text=f"どの案件か分からないメールが届きました：{mail.subject or '（件名なし）'}"))  # fmt: skip
    if case is not None and parent is not None and parent.kind == "inquiry":
        out.answer_to = parent.id
    if case is not None:
        db.add(CaseEvent(case_id=case.id, actor_id=None, type="mail.received",
                         data={"mail": mail.id, "kind": kind, "supplier": supplier_code,
                               "subject": mail.subject}))  # fmt: skip
    if case is not None and declined and supplier_code:
        await rfq.mark_answered(db, case, supplier_code, mail, declined=True)
    if case is not None and kind == "quote":
        files = atts or [("メール本文.eml", raw)]
        # 同じ原本がすでに入っていれば読み取りに回さない（同じ見積を 2 社に数えない）
        files = [(n, d) for n, d in files if not await ingest.duplicate_of(db, case, d)]
        if not files:
            mail.status = "noted"
            await db.flush()
            return out
        quotes = []
        for n, d in files:
            # シミュレータが返したデモの原本なら、記録済みの読み取りを引けるように結びつける
            fx = await demo_fixture(db, case.case_no, supplier_code, n, d)
            quotes += await ingest.receive(db, case, [(n, d)], user=None, source="mail", fixture=fx)
        mail.attachments = [
            {"filename": n, "size": len(d), "quote": q.key}
            for (n, d), q in zip(files, quotes, strict=True)
        ]
        mail.status = "ingested"
        out.quote_keys = [q.key for q in quotes]
        if supplier_code:
            await rfq.mark_answered(db, case, supplier_code, mail)
    await db.flush()
    return out


async def assign(db: AsyncSession, mail: MailMessage, case: Case, *, as_quote: bool) -> Received:
    """振り分け待ちのメールを、人が選んだ案件に入れる。as_quote なら見積として読み取りにかける。"""
    mail.case_id = case.id
    mail.status = "noted"
    out = Received(mail)
    if as_quote:
        raw = storage.load(mail.raw_path) if mail.raw_path else b""
        msg = parse(raw)
        files = attachments_of(msg) or [("メール本文.eml", raw)]
        quotes = await ingest.receive(db, case, files, user=None, source="mail")
        mail.kind = "quote"
        mail.status = "ingested"
        mail.attachments = [
            {"filename": n, "size": len(d), "quote": q.key}
            for (n, d), q in zip(files, quotes, strict=True)
        ]
        out.quote_keys = [q.key for q in quotes]
        if mail.supplier_code:
            await rfq.mark_answered(db, case, mail.supplier_code, mail)
    db.add(CaseEvent(case_id=case.id, actor_id=None, type="mail.assigned",
                     data={"mail": mail.id, "as_quote": as_quote}))  # fmt: skip
    await db.flush()
    return out
