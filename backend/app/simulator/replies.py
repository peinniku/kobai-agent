"""仕入先の返信を作る（docs/m5_mail.md §6）。

- 見積依頼 → 見積の原本（M1 の生成器）を添付して返す。メール本文で見積を返す会社（サンライズ・
  グローバルテックサプライ）は、本文そのものが見積
- 照会 → 案件のシナリオの表（domain/cases の inquiry_scenarios）の文で答える
- 辞退 → 定型の辞退文

見積の中身は、シミュレータ用の見積（domain/simulator）→ 基準案件の見積 → 仕入先マスタとカタログ
から作る見積、の順に探す。日付は基準日の世界で書かれているので、デモの日付へ写してから返す。
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, timedelta
from email import message_from_bytes, policy
from email.message import EmailMessage
from email.utils import format_datetime, formataddr, make_msgid, parseaddr
from functools import cache
from pathlib import Path
from typing import Any

import yaml

from app.core.clock import now
from app.core.config import get_settings
from app.docgen import render
from app.docgen.base import EXTENSIONS
from app.domain.calendar import add_business_days
from app.domain.loader import World, load_world
from app.domain.schema import CaseFile, Quote, Supplier

DateShift = Callable[[date], date]
TEXT_FORMATS = {"mail_body", "mail_body_en"}


@dataclass
class Incoming:
    """届いた依頼・照会のうち、返信に要るところ。"""

    message_id: str
    from_name: str
    from_addr: str
    to_addr: str
    subject: str
    body: str
    case_no: str | None
    kind: str  # rfq / inquiry / other


@dataclass
class Reply:
    subject: str
    body: str
    attachments: list[tuple[str, bytes]] = field(default_factory=list)
    note: str = ""  # 画面に出す一言（何を返すか）


@cache
def world() -> World:
    return load_world()


@cache
def _sim_quotes(domain_dir: Path) -> dict[str, list[Quote]]:
    out: dict[str, list[Quote]] = {}
    d = domain_dir / "simulator"
    if d.is_dir():
        for f in sorted(d.glob("*.yaml")):
            data = yaml.safe_load(f.read_text(encoding="utf-8"))
            out[data["case_no"]] = [Quote.model_validate(q) for q in data.get("quotes", [])]
    return out


def supplier_by_addr(addr: str) -> Supplier | None:
    addr = addr.lower()
    return next((s for s in world().suppliers if s.contact.email.lower() == addr), None)


@cache
def measure_template(t: int) -> CaseFile | None:
    """作業時間の実測用の型（domain/measure/T{t}.yaml）。"""
    path = get_settings().domain_dir / "measure" / f"T{t}.yaml"
    if not path.exists():
        return None
    return CaseFile.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))


def case_of(case_no: str | None) -> CaseFile | None:
    """基準案件か、実測用の案件（REQ-2026-77{型}{連番}）。"""
    if case_no and (m := re.fullmatch(r"REQ-2026-77(\d)\d", case_no)):
        tpl = measure_template(int(m.group(1)))
        return tpl.model_copy(update={"case_no": case_no}) if tpl else None
    from app.seed.background import background_case

    return next((c for c in world().cases if c.case_no == case_no), None) or background_case(
        world(), case_no
    )


def english(s: Supplier) -> bool:
    return s.quote_format == "mail_body_en"


def _generic_quote(case: CaseFile, s: Supplier) -> Quote:
    """見積の用意がない依頼：カタログの標準単価に、評価ごとの値付けを掛けて作る。"""
    w = world()
    product = next(p for p in w.catalog.products if p.code == case.request.product)
    base = product.standard_unit_price or case.request.estimated_unit_price
    unit = round(base * {"A": 1.02, "B": 0.98, "C": 0.96, "D": 0.95}[s.rank] / 10) * 10
    qty = case.request.quantity
    issued = w.company.anchor
    return Quote.model_validate({
        "id": f"Q-{case.case_no[-4:]}-{s.code[-3:]}", "supplier": s.code, "format": s.quote_format,
        "channel": "mail", "quote_no": f"{s.code[-3:]}-{case.case_no[-4:]}-01",
        "issued_on": issued, "valid_until": issued + timedelta(days=30),
        "lines": [{"description": product.name, "unit_price": unit, "quantity": qty,
                   "amount": unit * qty}],
        "stated_subtotal": unit * qty, "shipping": {"mode": "included"},
        "delivery": {"kind": "arrival",
                     "date": add_business_days(case.request.desired_date - timedelta(days=10), 0)},
        "requirements": {r.id: "base" for r in case.request.requirements},
    })  # fmt: skip


def quote_for(case: CaseFile, s: Supplier) -> Quote:
    for q in _sim_quotes(get_settings().domain_dir).get(case.case_no, []):
        if q.supplier == s.code:
            return q
    for q in case.quotes:
        if q.supplier == s.code:
            return q
    return _generic_quote(case, s)


def _family(name: str) -> str:
    """「北村 蓮（朝凪精密工業株式会社）」→「北村」"""
    return name.split("（")[0].split()[0] if name.strip() else ""


def _sign(s: Supplier) -> str:
    if english(s):
        return f"Best regards,\n\n{s.contact.name}\nSales, {s.name_en or s.name}"
    return f"――――――――――――\n{s.name}\n{s.contact.name}\n{s.contact.email}"


def _greet(inc: Incoming, s: Supplier) -> str:
    who = _family(inc.from_name)
    if english(s):
        return f"Dear {who}-san," if who else "Dear Sir or Madam,"
    return (
        f"{world().company.company.name}\n{who} 様\n\n"
        f"いつもお世話になっております。\n{s.name}の{s.contact.name.split()[0]}です。"
    )


def _re(subject: str) -> str:
    return subject if subject.lower().startswith("re:") else f"Re: {subject}"


def rfq_reply(inc: Incoming, s: Supplier, shift: DateShift) -> Reply:
    case = case_of(inc.case_no)
    if case is None:
        return decline_reply(inc, s, reason="該当する依頼が見当たらないため")
    q = quote_for(case, s)
    r = render(world(), case, q, shift=shift)
    if q.format in TEXT_FORMATS:
        # 本文そのものが見積。生成したメールの本文を返信の本文にする
        m = message_from_bytes(r.content, policy=policy.default)
        assert isinstance(m, EmailMessage)
        part = m.get_body(preferencelist=("plain",))
        body = str(part.get_content()).strip() if part is not None else ""
        return Reply(_re(inc.subject), body, [], note=f"本文で見積（{q.quote_no}）")
    filename = f"{q.quote_no}.{EXTENSIONS[q.format]}"
    if english(s):
        body = (
            f"{_greet(inc, s)}\n\nThank you for your request for quotation.\n"
            f"Please find our quotation attached.\n\n{_sign(s)}"
        )
    else:
        body = (
            f"{_greet(inc, s)}\n\nお見積りのご依頼をいただき、ありがとうございます。\n"
            f"見積書を添付いたしましたので、ご査収のほどよろしくお願いいたします。\n\n{_sign(s)}"
        )
    return Reply(_re(inc.subject), body, [(filename, r.content)], note=f"見積書 {filename}")


def _dates_in(obj: Any) -> list[date]:
    if isinstance(obj, date):
        return [obj]
    if isinstance(obj, dict):
        return [d for v in obj.values() for d in _dates_in(v)]  # pyright: ignore[reportUnknownVariableType]
    return []


def scenario_text(case: CaseFile, scenario: str, supplier: str, shift: DateShift) -> str | None:
    """シナリオの回答文。文中の「10月9日」などはデモの日付へ写す。"""
    table = (case.model_extra or {}).get("inquiry_scenarios", {})
    sc = table.get(scenario) or table.get("default")
    if not sc:
        return None
    qids = {q.id for q in case.quotes if q.supplier == supplier}
    for qid, rep in sc.get("replies", {}).items():
        if qid in qids:
            text = str(rep["text"])
            for d in _dates_in(rep.get("patch", {})):
                m = shift(d)
                text = text.replace(f"{d.month}月{d.day}日", f"{m.month}月{m.day}日")
            return text
    return None


def scenarios_of(case: CaseFile) -> dict[str, dict[str, Any]]:
    return (case.model_extra or {}).get("inquiry_scenarios", {}) or {}


def inquiry_reply(inc: Incoming, s: Supplier, scenario: str, shift: DateShift) -> Reply:
    case = case_of(inc.case_no)
    text = scenario_text(case, scenario, s.code, shift) if case else None
    answer = text or "お問い合わせの件、確認のうえ改めてご連絡いたします。"
    body = (
        f"{_greet(inc, s)}\n\nお問い合わせの件、下記のとおりご回答いたします。\n\n"
        f"{answer}\n\n引き続きよろしくお願いいたします。\n\n{_sign(s)}"
    )
    return Reply(_re(inc.subject), body, [], note=answer)


def decline_reply(inc: Incoming, s: Supplier, reason: str = "") -> Reply:
    if english(s):
        body = (
            f"{_greet(inc, s)}\n\nThank you for your request. Unfortunately, we must decline "
            f"to quote on this occasion.\n\n{_sign(s)}"
        )
    else:
        why = f"{reason}、" if reason else ""
        body = (
            f"{_greet(inc, s)}\n\nお見積りのご依頼をいただき、ありがとうございます。\n"
            f"誠に恐縮ながら、{why}今回は辞退させていただきます。\n"
            f"またの機会がございましたら、よろしくお願いいたします。\n\n{_sign(s)}"
        )
    return Reply(_re(inc.subject), body, [], note="辞退")


def auto_reply(inc: Incoming, s: Supplier, scenario: str, shift: DateShift) -> Reply:
    if inc.kind == "rfq":
        return rfq_reply(inc, s, shift)
    return inquiry_reply(inc, s, scenario, shift)


def build(inc: Incoming, s: Supplier, reply: Reply) -> EmailMessage:
    msg = EmailMessage()
    msg["From"] = formataddr((s.contact.name, s.contact.email))
    msg["To"] = formataddr((inc.from_name, inc.from_addr))
    msg["Subject"] = reply.subject
    msg["Date"] = format_datetime(now())
    msg["Message-ID"] = make_msgid(domain=s.contact.email.split("@")[1])
    msg["In-Reply-To"] = inc.message_id
    msg["References"] = inc.message_id
    msg.set_content(reply.body)
    for name, data in reply.attachments:
        maintype, subtype = _mime(name)
        msg.add_attachment(data, maintype=maintype, subtype=subtype, filename=name)
    return msg


def _mime(name: str) -> tuple[str, str]:
    ext = name.rsplit(".", 1)[-1].lower()
    return {
        "pdf": ("application", "pdf"),
        "xlsx": ("application", "vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
        "docx": ("application", "vnd.openxmlformats-officedocument.wordprocessingml.document"),
        "csv": ("text", "csv"),
        "html": ("text", "html"),
        "jpg": ("image", "jpeg"),
        "eml": ("message", "rfc822"),
    }.get(ext, ("application", "octet-stream"))


def _kind_of(subject: str) -> str:
    """目印のヘッダがないとき（人が書いたメールなど）は件名で見分ける。"""
    if re.search(r"見積|Quotation|RFQ", subject, re.IGNORECASE):
        return "rfq"
    return "inquiry"


def incoming_of(msg: EmailMessage) -> Incoming:
    name, addr = parseaddr(str(msg["From"] or ""))
    part = msg.get_body(preferencelist=("plain",))
    subject = str(msg["Subject"] or "")
    case_no = str(msg["X-Kobai-Case"] or "") or None
    if case_no is None and (m := re.search(r"\[(REQ-\d{4}-\d{4})\]", subject)):
        case_no = m.group(1)
    return Incoming(
        message_id=str(msg["Message-ID"] or ""), from_name=name, from_addr=addr,
        to_addr=parseaddr(str(msg["To"] or ""))[1], subject=subject,
        body=str(part.get_content()).strip() if part is not None else "",
        case_no=case_no, kind=str(msg["X-Kobai-Kind"] or "") or _kind_of(subject),
    )  # fmt: skip
