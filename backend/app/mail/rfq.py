"""見積依頼（docs/m5_mail.md §3）：候補・必要社数・定型文・送信・回答の記録。

文面は定型文をコードで作る（決まった内容を正確に、費用 0）。担当者は送る前に直せる。
英語で見積を返す会社（quote_format が mail_body_en）には英語の定型文。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import now, today
from app.core.config import Settings
from app.domain.calendar import add_business_days
from app.domain.rules import Candidate, quotes_needed, rfq_candidates
from app.mail import transport
from app.models import Case, CaseEvent, MailMessage, Rfq, Supplier, User
from app.modules.cases.evaluation import build_input

WEEKDAY = "月火水木金土日"
ANSWER_BUSINESS_DAYS = 5  # 回答期限の既定：今日から 5 営業日


@dataclass
class Draft:
    supplier_code: str
    to_name: str
    to_addr: str
    subject: str
    body: str
    language: str  # ja / en


def estimate(case: Case) -> int:
    """見込額（依頼書の見込単価 × 数量）。第 7 条の社数はこれで決める。"""
    return case.estimated_unit_price * case.quantity


def default_due(case: Case) -> date:
    due = add_business_days(today(), ANSWER_BUSINESS_DAYS)
    return min(due, case.desired_date)


async def candidates(db: AsyncSession, case: Case) -> list[Candidate]:
    ci, _ = await build_input(db, case)
    return rfq_candidates(case.category_code, ci.suppliers)


def needed(case: Case) -> int:
    return quotes_needed(estimate(case))


def _ja_date(d: date) -> str:
    return f"{d.year} 年 {d.month} 月 {d.day} 日（{WEEKDAY[d.weekday()]}）"


def _en_date(d: date) -> str:
    return d.strftime("%A, %B ") + f"{d.day}, {d.year}"


def _is_english(s: Supplier) -> bool:
    return s.quote_format == "mail_body_en"


@dataclass(frozen=True)
class Names:
    """文面に入れる自社・担当者・品目の名前（英語の依頼では英語の名前を使う）。"""

    company: str
    company_en: str | None = None
    buyer_en: str | None = None
    item_en: str | None = None


_UNIT_EN = {"台": "units", "脚": "chairs", "枚": "pcs", "箱": "boxes", "組": "sets", "巻": "rolls"}


def draft(case: Case, supplier: Supplier, buyer: User, due_on: date, names: Names) -> Draft:
    reqs = [r.text for r in case.requirements]
    item = case.product.name
    if _is_english(supplier):
        item_en = names.item_en or item
        unit = _UNIT_EN.get(case.unit, case.unit)
        company = names.company_en or names.company
        me = names.buyer_en or buyer.name
        subject = f"[{case.case_no}] Request for Quotation: {item_en} x {case.quantity}"
        # 必須条件と納入場所は依頼書の日本語のまま引用する（訳すと意味が変わりうるため）
        quoted = "\n".join(f"  - {t}" for t in reqs) or "  - None"
        body = f"""Dear {supplier.contact_name},

This is {me} from the Purchasing Section of {company.rstrip(".")}.
We would be grateful if you could send us a quotation for the following item.

- Request No.: {case.case_no}
- Item: {item_en} ({case.product_code})
- Quantity: {case.quantity} {unit}
- Desired arrival date: {_en_date(case.desired_date)}
- Please reply by: {_en_date(due_on)}

Quoted from our purchase request (in Japanese):
- Requirements:
{quoted}
- Delivery address: {case.delivery_location}{"" if names.item_en else f"{chr(10)}- Item name: {item}"}

Please include the following in your quotation:
addressee, quotation date, validity period, item, quantity, unit price, amount,
delivery (arrival) date, and how shipping and other charges are handled.
Please also let us know whether each requirement is met.

When replying, please reply to this email and keep [{case.case_no}] in the subject.

Best regards,

{me}
Purchasing Section, {company}
{buyer.email}"""
        return Draft(
            supplier.code, supplier.contact_name, supplier.contact_email, subject, body, "en"
        )

    subject = f"[{case.case_no}] お見積りのお願い（{item} {case.quantity} {case.unit}）"
    req_lines = "\n".join(f"　・{t}" for t in reqs) or "　・なし"
    dept = buyer.department
    body = f"""{supplier.name}
{supplier.contact_name} 様

いつもお世話になっております。
{names.company} {dept.name}の{buyer.name.split()[0]}です。

下記の品目につきまして、お見積りをお願いいたします。

■ 依頼番号：{case.case_no}
■ 品目：{item}
■ 数量：{case.quantity} {case.unit}
■ 必須条件：
{req_lines}
■ 希望納期：{_ja_date(case.desired_date)} 着
■ 納入場所：{case.delivery_location}
■ ご回答期限：{_ja_date(due_on)}

お見積書には、次の事項のご記載をお願いいたします。
宛先、見積日、有効期限、品目、数量、単価、金額、納期（着荷日）、送料・付帯費用の扱い
あわせて、必須条件を満たすかどうかもお知らせください。

ご返信の際は、件名の [{case.case_no}] を残したまま、このメールにご返信ください。

どうぞよろしくお願いいたします。

――――――――――――
{names.company}
{dept.parent} {dept.name}
{buyer.name}
{buyer.email}"""
    return Draft(supplier.code, supplier.contact_name, supplier.contact_email, subject, body, "ja")


@dataclass
class Sending:
    supplier_code: str
    subject: str
    body: str


async def send(
    db: AsyncSession,
    case: Case,
    buyer: User,
    mails: list[Sending],
    due_on: date,
    *,
    settings: Settings,
    company: str,
) -> list[Rfq]:
    """依頼メールを送り、仕入先ごとに依頼を記録する。案件は「見積回収中」へ。

    1 通ずつ送って記録する（途中で失敗したら、それまでに送った分は残る）。"""
    sups = {s.code: s for s in (await db.scalars(select(Supplier))).all()}
    out = []
    for m in mails:
        s = sups[m.supplier_code]
        msg = transport.build(
            transport.Outgoing(
                from_name=f"{buyer.name}（{company}）", from_addr=buyer.email,
                to_name=s.contact_name, to_addr=s.contact_email,
                subject=m.subject, body=m.body, case_no=case.case_no, kind="rfq",
            ),
            settings.mail_domain,
        )  # fmt: skip
        await transport.send(settings, msg)
        mail = MailMessage(
            direction="out", kind="rfq", status="sent", case_id=case.id,
            supplier_code=s.code, from_addr=buyer.email, to_addr=s.contact_email,
            subject=m.subject, body=m.body, message_id=str(msg["Message-ID"]),
            created_by=buyer.id, sent_at=now(),
        )  # fmt: skip
        db.add(mail)
        await db.flush()
        rfq = Rfq(case_id=case.id, supplier_code=s.code, mail_id=mail.id, due_on=due_on)
        db.add(rfq)
        out.append(rfq)
    db.add(CaseEvent(case_id=case.id, actor_id=buyer.id, type="rfq.sent",
                     data={"suppliers": [m.supplier_code for m in mails],
                           "due_on": due_on.isoformat()}))  # fmt: skip
    if case.status == "received":
        case.status = "collecting"
    await db.flush()
    return out


async def mark_answered(
    db: AsyncSession, case: Case, supplier_code: str, mail: MailMessage, *, declined: bool = False
) -> None:
    """見積の返信（または辞退）が来た依頼に印を付ける。全社から返ったら「確認・比較中」へ。"""
    rfq = await db.scalar(
        select(Rfq)
        .where(Rfq.case_id == case.id, Rfq.supplier_code == supplier_code,
               Rfq.answered_at.is_(None))
        .order_by(Rfq.id.desc())
    )  # fmt: skip
    if rfq is None:
        return
    rfq.answered_at = mail.sent_at or now()
    rfq.answer_mail_id = mail.id
    rfq.declined = declined
    await db.flush()
    open_ = await db.scalar(
        select(Rfq.id).where(Rfq.case_id == case.id, Rfq.answered_at.is_(None),
                             Rfq.declined.is_(False))
    )  # fmt: skip
    quoted = await db.scalar(
        select(Rfq.id).where(Rfq.case_id == case.id, Rfq.answered_at.is_not(None),
                             Rfq.declined.is_(False))
    )  # fmt: skip
    # 全社から返り、見積が 1 通でもあれば比較へ。全社が辞退したなら、ほかの仕入先に依頼できるよう回収中のまま
    if open_ is None and quoted is not None and case.status == "collecting":
        case.status = "comparing"


def reminder(
    case: Case, supplier: Supplier, original_subject: str, due_on: date, buyer: User, company: str
) -> tuple[str, str]:
    """回答期限を過ぎた依頼の催促（件名と本文）。元の依頼への返信として送る。"""
    if _is_english(supplier):
        subject = f"Reminder: {original_subject}"
        body = f"""Dear {supplier.contact_name},

We have not yet received your quotation for our request {case.case_no}, sent earlier.
If you are still able to quote, we would appreciate your reply by {_en_date(due_on)}.
If you are unable to quote this time, please let us know.

Please reply to this email and keep [{case.case_no}] in the subject.

Best regards,

{buyer.name}
{company}
{buyer.email}"""
        return subject, body
    subject = f"【再送】{original_subject}"
    body = f"""{supplier.name}
{supplier.contact_name} 様

いつもお世話になっております。{company}の{buyer.name.split()[0]}です。

先日お送りした見積依頼（依頼番号 {case.case_no}）につきまして、
まだお見積りをいただいていないため、あらためてご連絡いたしました。

お手数ですが、{_ja_date(due_on)}までにご回答いただけますと幸いです。
今回のお見積りが難しい場合も、その旨をお知らせください。

ご返信の際は、件名の [{case.case_no}] を残したまま、このメールにご返信ください。

どうぞよろしくお願いいたします。

{buyer.name}
{buyer.email}"""
    return subject, body


async def remind(
    db: AsyncSession,
    case: Case,
    buyer: User,
    rows: list[Rfq],
    due_on: date,
    *,
    settings: Settings,
    company: str,
) -> None:
    """回答のない依頼に催促を送り、回答期限を延ばす（期限切れの知らせも取り消す）。"""
    sups = {s.code: s for s in (await db.scalars(select(Supplier))).all()}
    for r in rows:
        s = sups[r.supplier_code]
        original = await db.get(MailMessage, r.mail_id)
        subject, body = reminder(
            case, s, original.subject if original else f"[{case.case_no}]", due_on, buyer, company
        )
        msg = transport.build(
            transport.Outgoing(
                from_name=f"{buyer.name}（{company}）", from_addr=buyer.email,
                to_name=s.contact_name, to_addr=s.contact_email, subject=subject, body=body,
                case_no=case.case_no, kind="rfq", in_reply_to=original.message_id if original else None,
            ),
            settings.mail_domain,
        )  # fmt: skip
        await transport.send(settings, msg)
        db.add(MailMessage(
            direction="out", kind="rfq", status="sent", case_id=case.id, supplier_code=s.code,
            from_addr=buyer.email, to_addr=s.contact_email, subject=subject, body=body,
            message_id=str(msg["Message-ID"]), created_by=buyer.id, sent_at=now(),
        ))  # fmt: skip
        r.due_on = due_on
        r.overdue_at = None
    db.add(CaseEvent(case_id=case.id, actor_id=buyer.id, type="rfq.reminded",
                     data={"suppliers": [r.supplier_code for r in rows], "due_on": due_on.isoformat()}))  # fmt: skip
    await db.flush()
