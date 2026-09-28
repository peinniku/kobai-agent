"""照会ループ（docs/m5_mail.md §5）：足りない項目を仕入先に尋ね、回答で補って判定し直す。

- 何を尋ねるかはコードが判定から決める（R-B6 の記載のない項目、R-B8 の充足が不明な必須条件、
  R-B7 の有効期限切れ → 再見積、R-B9 の明細と小計の食い違い → 確認）
- 文面は定型文（依頼と同じく、担当者が送る前に直せる）
- 回答の読み取りだけ AI を使う。照会した項目の値だけを、本文からの引用付きで読ませ、
  コードが「引用が本文にあるか」「値が引用と合うか」を確かめる。合わなければ補わず、人に回す
- 補った値は出所「照会回答」付きで見積に入れる。取り消せる
"""

from __future__ import annotations

import hashlib
import logging
import re
import unicodedata
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm.attributes import flag_modified

from app.core.clock import now, today
from app.core.config import Settings
from app.ingest.service import set_path
from app.llm.service import DbCallStore, LLMService, Mode
from app.llm.types import LLMError, LLMRequest, LLMUnavailable, TextPart
from app.mail import transport
from app.mail.rfq import _UNIT_EN, Names, _en_date, _ja_date  # pyright: ignore[reportPrivateUsage]
from app.models import Case, CaseEvent, CaseQuote, Inquiry, MailMessage, Supplier, User
from app.modules.meta import demo_meta
from app.seed.dates import DateMapper

log = logging.getLogger("kobai.inquiry")

TASK = "inquiry_answer"
PROMPT_VERSION = "1"

LABEL_JA = {
    "delivery": "納期（貴社から当社への着荷日）",
    "shipping": "送料（金額、または送料込みかどうか）",
    "valid_until": "お見積りの有効期限",
}
LABEL_EN = {
    "delivery": "Delivery date (arrival at our site)",
    "shipping": "Shipping charges (amount, or whether included)",
    "valid_until": "Validity period of the quotation",
}
SHORT = {"delivery": "納期", "shipping": "送料", "valid_until": "有効期限"}


# ---- 何を尋ねるか ---------------------------------------------------------------------


@dataclass
class Need:
    quote_key: str
    supplier_code: str
    kind: str  # missing / requote / confirm
    fields: list[str]
    labels: list[str]  # 画面に出す短い名前


async def needs(db: AsyncSession, case: Case) -> list[Need]:
    """いまの判定から、照会が要る見積と項目。回答待ちの照会がある見積は除く。"""
    from app.modules.cases.evaluation import build_input, judge_date_for, safe_evaluate

    ci, rows = await build_input(db, case)
    ev = safe_evaluate(ci, await judge_date_for(db, case))
    waiting = set(
        (
            await db.scalars(
                select(Inquiry.quote_key).where(
                    Inquiry.case_id == case.id, Inquiry.status == "sent"
                )
            )
        ).all()
    )
    req_text = {r.key: r.text for r in case.requirements}
    out = []
    for q in ci.quotes:
        e = ev.quotes.get(q.id)
        if e is None or q.id in waiting or q.id not in rows:
            continue
        f = e.findings
        if f.get("R-B7") and f["R-B7"].result == "fail":
            out.append(Need(q.id, q.supplier, "requote", ["valid_until"], ["再見積"]))
            continue
        fields = list(e.missing_fields)
        fields += [f"requirements.{k}" for k, v in q.requirements.items() if v == "unknown"]
        if fields:
            labels = [SHORT.get(x) or f"「{req_text.get(x.split('.', 1)[1], x)}」" for x in fields]
            out.append(Need(q.id, q.supplier, "missing", fields, labels))
        elif f.get("R-B9") and f["R-B9"].result == "warn":
            out.append(Need(q.id, q.supplier, "confirm", ["amount"], ["金額の確認"]))
    return out


# ---- 文面（定型文） --------------------------------------------------------------------


@dataclass
class Draft:
    quote_key: str
    supplier_code: str
    kind: str
    fields: list[str]
    to_name: str
    to_addr: str
    subject: str
    body: str
    language: str


def _english(s: Supplier) -> bool:
    return s.quote_format == "mail_body_en"


def draft(
    case: Case, need: Need, quote: dict[str, Any], s: Supplier, buyer: User, names: Names
) -> Draft:
    req_text = {r.key: r.text for r in case.requirements}
    qno = quote.get("quote_no") or need.quote_key
    issued = date.fromisoformat(quote["issued_on"]) if quote.get("issued_on") else None
    if _english(s):
        me = names.buyer_en or buyer.name
        company = names.company_en or names.company
        if need.kind == "requote":
            ask = (
                f"The validity period of your quotation (No. {qno}) has expired. "
                "Could you kindly send us an updated quotation?"
            )
        elif need.kind == "confirm":
            ask = (
                f"In your quotation (No. {qno}), the sum of the line items does not match the "
                "stated subtotal. Could you please confirm the correct amount?"
            )
        else:
            items = "\n".join(
                f"- {LABEL_EN.get(x) or 'Whether this requirement is met: ' + req_text.get(x.split('.', 1)[1], x)}"
                for x in need.fields
            )
            ask = (
                f"Thank you for your quotation (No. {qno}"
                f"{', dated ' + _en_date(issued) if issued else ''}).\n"
                f"The following points are not stated in the quotation. Could you please let us know?\n\n{items}"
            )
        subject = f"[{case.case_no}] Inquiry about your quotation {qno}"
        body = (
            f"Dear {s.contact_name},\n\nThis is {me} from the Purchasing Section of "
            f"{company.rstrip('.')}.\n\n{ask}\n\n"
            f"Item: {names.item_en or case.product.name} x {case.quantity} "
            f"{_UNIT_EN.get(case.unit, case.unit)}\n\n"
            f"Please reply to this email, keeping [{case.case_no}] in the subject.\n\n"
            f"Best regards,\n\n{me}\nPurchasing Section, {company}\n{buyer.email}"
        )
        return Draft(need.quote_key, s.code, need.kind, need.fields, s.contact_name,
                     s.contact_email, subject, body, "en")  # fmt: skip

    dept = buyer.department
    if need.kind == "requote":
        subject = f"[{case.case_no}] 再見積のお願い（お見積書 No. {qno}）"
        ask = (
            f"先日いただいたお見積書（No. {qno}）の有効期限が過ぎておりました。\n"
            "恐れ入りますが、同じ条件で改めてお見積りをいただけますでしょうか。"
        )
    elif need.kind == "confirm":
        subject = f"[{case.case_no}] お見積書の金額のご確認（No. {qno}）"
        ask = (
            f"お見積書（No. {qno}）について、明細の金額の合計と小計が一致しておりませんでした。\n"
            "正しい金額をご確認いただけますでしょうか。"
        )
    else:
        subject = f"[{case.case_no}] お見積書についてのお問い合わせ（No. {qno}）"
        items = "\n".join(
            f"■ {LABEL_JA.get(x) or '「' + req_text.get(x.split('.', 1)[1], x) + '」を満たすかどうか'}"
            for x in need.fields
        )
        ask = (
            f"{_ja_date(issued) + '付けの' if issued else ''}お見積書（No. {qno}）をいただき、"
            "ありがとうございました。\n"
            f"お見積書に記載のなかった下記の点について、お教えいただけますでしょうか。\n\n{items}"
        )
    body = f"""{s.name}
{s.contact_name} 様

いつもお世話になっております。
{names.company} {dept.name}の{buyer.name.split()[0]}です。

{ask}

（品目：{case.product.name} {case.quantity} {case.unit}）

ご返信の際は、件名の [{case.case_no}] を残したまま、このメールにご返信ください。
どうぞよろしくお願いいたします。

――――――――――――
{names.company}
{dept.parent} {dept.name}
{buyer.name}
{buyer.email}"""
    return Draft(need.quote_key, s.code, need.kind, need.fields, s.contact_name, s.contact_email,
                 subject, body, "ja")  # fmt: skip


@dataclass
class Sending:
    quote_key: str
    supplier_code: str
    kind: str
    fields: list[str]
    subject: str
    body: str


async def send(
    db: AsyncSession,
    case: Case,
    buyer: User,
    mails: list[Sending],
    *,
    settings: Settings,
    company: str,
) -> list[Inquiry]:
    """照会メールを送り、照会を記録する。案件は「仕入先照会中」へ（推薦は保留のまま）。"""
    sups = {s.code: s for s in (await db.scalars(select(Supplier))).all()}
    out = []
    for m in mails:
        s = sups[m.supplier_code]
        msg = transport.build(
            transport.Outgoing(
                from_name=f"{buyer.name}（{company}）", from_addr=buyer.email,
                to_name=s.contact_name, to_addr=s.contact_email, subject=m.subject, body=m.body,
                case_no=case.case_no, kind="inquiry",
            ),
            settings.mail_domain,
        )  # fmt: skip
        await transport.send(settings, msg)
        mail = MailMessage(
            direction="out", kind="inquiry", status="sent", case_id=case.id, supplier_code=s.code,
            from_addr=buyer.email, to_addr=s.contact_email, subject=m.subject, body=m.body,
            message_id=str(msg["Message-ID"]), created_by=buyer.id, sent_at=now(),
        )  # fmt: skip
        db.add(mail)
        await db.flush()
        inq = Inquiry(case_id=case.id, quote_key=m.quote_key, supplier_code=s.code, kind=m.kind,
                      fields=m.fields, mail_id=mail.id, status="sent")  # fmt: skip
        db.add(inq)
        out.append(inq)
    db.add(CaseEvent(case_id=case.id, actor_id=buyer.id, type="inquiry.sent",
                     data={"quotes": [m.quote_key for m in mails],
                           "fields": {m.quote_key: m.fields for m in mails}}))  # fmt: skip
    if case.status in ("comparing", "collecting"):
        case.status = "inquiring"
    await db.flush()
    return out


# ---- 回答を読む（AI） -------------------------------------------------------------------

SYSTEM = """あなたは購買担当の補助です。仕入先に照会したメールへの回答から、照会した項目の値だけを読み取ります。

規則：
1. 照会した項目（fields）以外は読まない。本文に書かれていない値は作らない。
2. 各項目について、値の根拠になる一文を本文からそのまま抜き出して quote に入れる（言い換えない・要約しない）。
3. 「確認して改めて連絡します」「未定」「調整中」など、値が決まっていない回答は status を unclear にする。
   値が読み取れて一つに決まるときだけ answered にする。
4. 日付は YYYY-MM-DD。年が書かれていなければ、照会日以降で最も近い日付の年を補う。
   「着」「お届け」「納品」は delivery_kind=arrival、「出荷」「発送」は shipment。
5. 送料：金額があれば shipping_mode=separate と amount（円、数字だけ）。税込か税抜かが書いてあれば tax に
   included / excluded、書いていなければ null。「送料込み」「無料」「サービス」なら shipping_mode=included。
6. 必須条件を満たすかの照会（requirements.〜）は、満たすなら requirement=base、満たせないなら unsatisfiable。
7. 有効期限（valid_until）は date に入れる。"""

SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "answers": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "field": {"type": "string"},
                    "status": {"type": "string", "enum": ["answered", "unclear"]},
                    "quote": {"type": "string"},
                    "delivery_kind": {
                        "type": ["string", "null"],
                        "enum": ["arrival", "shipment", None],
                    },
                    "date": {"type": ["string", "null"]},
                    "shipping_mode": {
                        "type": ["string", "null"],
                        "enum": ["separate", "included", None],
                    },
                    "amount": {"type": ["integer", "null"]},
                    "tax": {"type": ["string", "null"], "enum": ["included", "excluded", None]},
                    "requirement": {
                        "type": ["string", "null"],
                        "enum": ["base", "unsatisfiable", None],
                    },
                },
                "required": ["field", "status", "quote"],
            },
        }
    },
    "required": ["answers"],
}


def _norm(s: str) -> str:
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", s))


_MONTHS = [
    "january",
    "february",
    "march",
    "april",
    "may",
    "june",
    "july",
    "august",
    "september",
    "october",
    "november",
    "december",
]


def _mentions_date(quote: str, d: date) -> bool:
    q = unicodedata.normalize("NFKC", quote).lower()
    pats = [rf"(?<!\d){d.month}\s*月\s*{d.day}\s*日", rf"(?<!\d){d.month}\s*/\s*{d.day}(?!\d)",
            rf"{_MONTHS[d.month - 1]}\s+{d.day}(?!\d)", rf"{_MONTHS[d.month - 1][:3]}\.?\s+{d.day}(?!\d)",
            rf"(?<!\d){d.day}\s+{_MONTHS[d.month - 1]}"]  # fmt: skip
    return any(re.search(p, q) for p in pats)


def _mentions_amount(quote: str, n: int) -> bool:
    digits = re.sub(r"[,，\s]", "", unicodedata.normalize("NFKC", quote))
    return str(n) in re.findall(r"\d+", digits)


@dataclass
class Reading:
    field: str
    status: str  # answered / unclear
    quote: str
    value: Any = None  # 見積の項目に入れる値
    why: str = ""  # unclear の理由（画面に出す）


def verify(answer: dict[str, Any], body: str, asked: list[str]) -> Reading:
    """AI の読みを、コードで確かめて見積の項目の値にする。合わなければ unclear。"""
    f = str(answer.get("field", ""))
    quote = str(answer.get("quote") or "").strip()
    r = Reading(f, "unclear", quote)
    if f not in asked:
        r.why = "照会していない項目です"
        return r
    if answer.get("status") != "answered":
        r.why = "回答に値が書かれていません"
        return r
    if not quote or _norm(quote) not in _norm(body):
        r.why = "引用が本文に見当たりません"
        return r
    if f in ("delivery", "valid_until"):
        try:
            d = date.fromisoformat(str(answer.get("date")))
        except ValueError:
            r.why = "日付が読めません"
            return r
        if not _mentions_date(quote, d):
            r.why = "日付が引用と合いません"
            return r
        if f == "delivery":
            kind = answer.get("delivery_kind") or "arrival"
            r.value = {"kind": kind, "date": d.isoformat()}
        else:
            r.value = d.isoformat()
    elif f == "shipping":
        mode = answer.get("shipping_mode")
        if mode == "included":
            if not re.search(
                r"込|無料|サービス|いただきません|free|included|no charge", quote, re.I
            ):
                r.why = "送料込みと読める文がありません"
                return r
            r.value = {"mode": "included"}
        elif mode == "separate" and isinstance(answer.get("amount"), int):
            n = int(answer["amount"])
            if not _mentions_amount(quote, n):
                r.why = "金額が引用と合いません"
                return r
            # 規程の比較は税抜。税込だけが書かれていれば税抜に直す（10%）
            r.value = {"mode": "separate",
                       "amount": round(n / 1.1) if answer.get("tax") == "included" else n}  # fmt: skip
        else:
            r.why = "送料の値が読めません"
            return r
    elif f.startswith("requirements."):
        v = answer.get("requirement")
        if v not in ("base", "unsatisfiable"):
            r.why = "満たすかどうかが読めません"
            return r
        r.value = v
    else:
        r.why = "自動では補えない項目です"
        return r
    r.status = "answered"
    return r


async def _mapper(db: AsyncSession) -> DateMapper | None:
    try:
        m = await demo_meta(db)
    except RuntimeError:
        return None
    return DateMapper(m.anchor, m.anchor + timedelta(days=m.shift_days)) if m.shift_days else None


def _back(text: str, mapper: DateMapper | None) -> tuple[str, dict[str, str]]:
    """デモの日付で書かれた本文を基準日の世界へ戻す（記録済みの応答で答えられるように）。
    戻したい日付の表から、「10月6日」→「10月9日」のように文字列で置き換える。"""
    if mapper is None:
        return text, {}
    inv: dict[date, date] = {}
    a = mapper.anchor
    for i in range(-60, 180):
        d = a + timedelta(days=i)
        inv.setdefault(mapper(d), d)
    subs: dict[str, str] = {}

    def repl(m: re.Match[str]) -> str:
        mo, dy = int(m.group(1)), int(m.group(2))
        for demo, orig in inv.items():
            if demo.month == mo and demo.day == dy:
                s = f"{orig.month}月{orig.day}日"
                subs[s] = m.group(0)
                return s
        return m.group(0)

    return re.sub(r"(\d{1,2})月(\d{1,2})日", repl, text), subs


async def read_text(
    llm: LLMService,
    settings: Settings,
    fields: list[str],
    body: str,
    asked_on: date,
    *,
    mode: Mode = "auto",
    record: dict[str, Any] | None = None,
) -> list[Reading]:
    """回答の本文から、照会した項目の値を読む（AI）→ コードで確かめる。日付は本文のまま。"""
    req = LLMRequest(
        task=TASK, model=settings.llm_model_extract, system=SYSTEM,
        parts=[TextPart(f"照会日：{asked_on.isoformat()}\n照会した項目（fields）：{', '.join(fields)}\n\n"
                        f"回答のメール本文：\n{body}")],
        schema=SCHEMA, prompt_version=PROMPT_VERSION,
        # 記録を引く鍵は本文と項目だけで作る（照会日は年を補う手がかりで、デモの日付で日々ずれるため）
        identity="inquiry:" + hashlib.sha256(f"{','.join(fields)}\n{body}".encode()).hexdigest(),
    )  # fmt: skip
    resp = await llm.generate(req, mode=mode, record=record)
    answers = list((resp.data or {}).get("answers", []))
    out = []
    for f in fields:
        a = next((x for x in answers if x.get("field") == f), None)
        if a is None:
            out.append(Reading(f, "unclear", "", why="回答に見当たりません"))
        else:
            out.append(verify(a, body, fields))
    return out


async def read_answer(
    db: AsyncSession, inq: Inquiry, mail: MailMessage, *, settings: Settings, mode: Mode = "auto"
) -> list[Reading]:
    """デモの日付の本文を基準日の世界へ戻して読み（記録済みの応答を使えるように）、日付を戻す。"""
    mapper = await _mapper(db)
    body, subs = _back(mail.body, mapper)
    asked_on = today() if mapper is None else _back_date(today(), mapper)[0]
    readings = await read_text(
        LLMService(settings, DbCallStore(db)), settings, list(inq.fields), body, asked_on, mode=mode
    )
    if mapper is not None:
        for r in readings:
            for s, demo in subs.items():
                r.quote = r.quote.replace(s, demo)
            if isinstance(r.value, dict) and "date" in r.value:
                r.value["date"] = mapper(date.fromisoformat(r.value["date"])).isoformat()
            elif isinstance(r.value, str) and re.match(r"^\d{4}-\d{2}-\d{2}$", r.value):
                r.value = mapper(date.fromisoformat(r.value)).isoformat()
    return readings


def _back_date(d: date, mapper: DateMapper) -> tuple[date, bool]:
    a = mapper.anchor
    for i in range(-60, 180):
        x = a + timedelta(days=i)
        if mapper(x) >= d:
            return x, True
    return d, False


# ---- 補う・取り消す ---------------------------------------------------------------------

_PATH = {"delivery": "delivery", "shipping": "shipping", "valid_until": "valid_until"}


def _label(path: str, value: Any, req_text: dict[str, str]) -> str:
    if path == "delivery":
        d = date.fromisoformat(value["date"])
        return f"納期 {d.month}/{d.day}{'着' if value['kind'] == 'arrival' else '出荷'}"
    if path == "shipping":
        return "送料込み" if value["mode"] == "included" else f"送料 {value['amount']:,} 円"
    if path == "valid_until":
        d = date.fromisoformat(value)
        return f"有効期限 {d.month}/{d.day}"
    if path.startswith("requirements."):
        t = req_text.get(path.split(".", 1)[1], path)
        return f"「{t}」を{'満たす' if value == 'base' else '満たせない'}"
    return path


@dataclass
class Outcome:
    applied: list[dict[str, Any]] = field(default_factory=list)
    unclear: list[dict[str, Any]] = field(default_factory=list)


async def apply(
    db: AsyncSession, case: Case, inq: Inquiry, mail: MailMessage, readings: list[Reading]
) -> Outcome:
    """確かめた値を見積の項目に入れる（出所：照会回答）。読めないものは人に回す。"""
    q = await db.scalar(
        select(CaseQuote).where(CaseQuote.case_id == case.id, CaseQuote.key == inq.quote_key)
    )
    out = Outcome()
    req_text = {r.key: r.text for r in case.requirements}
    sup = await db.get(Supplier, inq.supplier_code)
    if q is None or q.data is None:
        return out
    data = dict(q.data)
    prov = dict(q.provenance or {})
    at = now().isoformat(timespec="seconds")
    for r in readings:
        if r.status != "answered":
            out.unclear.append({"field": r.field, "quote": r.quote, "why": r.why})
            continue
        path = _PATH.get(r.field, r.field)
        before = set_path(data, path, r.value)
        prov[path] = {"origin": "inquiry", "inquiry": inq.id, "mail": mail.id, "quote": r.quote,
                      "from": sup.name if sup else inq.supplier_code, "at": at, "was": before}  # fmt: skip
        out.applied.append({"path": path, "before": before, "after": r.value, "quote": r.quote,
                            "label": _label(path, r.value, req_text)})  # fmt: skip
    q.data, q.provenance = data, prov
    flag_modified(q, "data")
    flag_modified(q, "provenance")
    inq.status = "applied" if out.applied else "unclear"
    inq.answer_mail_id, inq.answered_at = mail.id, now()
    inq.result = {**(inq.result or {}), "applied": out.applied, "unclear": out.unclear}
    db.add(CaseEvent(case_id=case.id, actor_id=None, type="inquiry.answered",
                     data={"quote": inq.quote_key, "supplier": inq.supplier_code,
                           "applied": [a["label"] for a in out.applied],
                           "unclear": [u["field"] for u in out.unclear]}))  # fmt: skip
    await _settle(db, case)
    return out


async def _settle(db: AsyncSession, case: Case) -> None:
    """回答待ちの照会がなくなったら「確認・比較中」へ戻す。"""
    await db.flush()
    open_ = await db.scalar(
        select(Inquiry.id).where(Inquiry.case_id == case.id, Inquiry.status == "sent")
    )
    if open_ is None and case.status == "inquiring":
        case.status = "comparing"


async def received(
    db: AsyncSession, case: Case, mail: MailMessage, parent: MailMessage, *, settings: Settings
) -> Inquiry | None:
    """照会への返信が届いた。見積の添付があれば（再見積）それは見積として取り込まれるので、
    ここでは照会を「回答あり」にするだけ。本文の回答は AI で読んで補う。"""
    inq = await db.scalar(select(Inquiry).where(Inquiry.mail_id == parent.id))
    if inq is None or inq.status != "sent":
        return None
    if inq.kind != "missing":
        inq.status, inq.answer_mail_id, inq.answered_at = "answered", mail.id, now()
        await _settle(db, case)
        return inq
    try:
        readings = await read_answer(db, inq, mail, settings=settings)
    except (LLMUnavailable, LLMError) as e:
        log.warning("照会の回答を読めませんでした %s: %s", inq.id, e)
        readings = [
            Reading(f, "unclear", "", why=f"自動で読めませんでした（{e}）") for f in inq.fields
        ]
    await apply(db, case, inq, mail, readings)
    return inq


async def undo(db: AsyncSession, case: Case, inq: Inquiry, *, user: User) -> None:
    """照会の回答で補った値を元に戻す。"""
    q = await db.scalar(
        select(CaseQuote).where(CaseQuote.case_id == case.id, CaseQuote.key == inq.quote_key)
    )
    if q is None or q.data is None or inq.status != "applied":
        raise ValueError("取り消せる照会の回答ではありません")
    data, prov = dict(q.data), dict(q.provenance or {})
    for a in (inq.result or {}).get("applied", []):
        set_path(data, a["path"], a["before"])
        prov.pop(a["path"], None)
    q.data, q.provenance = data, prov
    flag_modified(q, "data")
    flag_modified(q, "provenance")
    inq.status = "undone"
    db.add(CaseEvent(case_id=case.id, actor_id=user.id, type="inquiry.undone",
                     data={"quote": inq.quote_key, "inquiry": inq.id}))  # fmt: skip
    await db.flush()
