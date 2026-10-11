"""検証と正規化（docs/m3_ingest.md §5）。LLM の答えを、確かめながら見積の下書きにする。

- 値は LLM の value を使うが、その値が引用（quote）の中に本当にあるかを確かめる。
- 引用が原本に実在するかを確かめる（画像の原本では確かめられないので None）。
- 相対の有効期限・税込・和暦などはコードが計算する。
- 怪しいところは issues に「要確認」として残す。値は消さない（人が見て直す）。
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Sequence
from contextlib import suppress
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any, Literal, Protocol

from pydantic import BaseModel

from app.domain.schema import (
    Delivery,
    DeliveryArrival,
    DeliveryShipment,
    DeliveryUnspecified,
    Quote,
    QuoteLine,
    QuoteOption,
    Shipping,
    ShippingFreeOver,
    ShippingIncluded,
    ShippingSeparate,
    ShippingUnspecified,
)
from app.ingest.preprocess import normalize_for_match

IssueKind = Literal[
    "not_in_document",  # 引用が原本に見つからない
    "value_not_in_quote",  # 値が引用の中にない
    "line_arithmetic",  # 単価 × 数量 ≠ 金額
    "tax_converted",  # 税込から税抜に換算した
    "currency",  # 円以外
    "unit",  # 依頼書と単位が違う
    "date_order",  # 有効期限が発行日より前
    "unknown_supplier",  # 仕入先マスタにない
    "delivery_kind",  # 着荷／出荷の読み分けが怪しい
    "option_link",  # 必須条件を満たすオプションが見つからない
    "unreadable",  # 必要な値が読めない
    "tax_conflict",  # 税込と読んだが、原本には別に消費税の行がある
    "quantity",  # 依頼の数量の行がない（別の依頼の見積かもしれない）
]

# 総調達コストと判定に効く項目。ここに問題があれば上位モデルでやり直し、確定の前に人が見る
KEY_KINDS = {
    "not_in_document",
    "value_not_in_quote",
    "line_arithmetic",
    "unreadable",
    "tax_conflict",
}


class Source(BaseModel):
    quote: str
    where: str
    verified: bool | None  # None：画像の原本なので確かめられない


class Issue(BaseModel):
    field: str
    kind: IssueKind
    message: str


class DraftLine(BaseModel):
    description: str
    quantity: int | None
    unit: str
    unit_price: int | None
    amount: int | None


class QuoteDraft(BaseModel):
    supplier_name: str | None = None
    supplier_code: str | None = None
    quote_no: str | None = None
    issued_on: date | None = None
    valid_until: date | None = None
    currency: str = "JPY"
    tax_basis: Literal["excluded", "included", "unknown"] = "excluded"
    lines: list[DraftLine] = []
    stated_subtotal: int | None = None
    discount: int = 0
    shipping: Shipping = ShippingUnspecified(mode="unspecified")
    delivery: Delivery = DeliveryUnspecified(kind="unspecified")
    min_order_qty: int | None = None
    options: list[QuoteOption] = []
    requirements: dict[str, str] = {}
    other_notes: list[str] = []
    sources: dict[str, Source] = {}
    issues: list[Issue] = []

    @property
    def key_issues(self) -> list[Issue]:
        return [i for i in self.issues if i.kind in KEY_KINDS]

    def lines_complete(self) -> bool:
        return bool(self.lines) and all(
            li.quantity is not None and li.unit_price is not None and li.amount is not None
            for li in self.lines
        )

    def to_quote(
        self, *, quote_id: str, fmt: Any, channel: Any, fallback_issued: date
    ) -> Quote | None:
        """判定エンジンに渡せる形。明細が読めていなければ None（人が埋めるまで判定しない）。"""
        if not self.lines_complete() or self.supplier_code is None:
            return None
        lines = [
            QuoteLine(
                description=li.description,
                unit_price=li.unit_price or 0,
                quantity=li.quantity or 1,
                amount=li.amount or 0,
            )
            for li in self.lines
        ]
        return Quote(
            id=quote_id,
            supplier=self.supplier_code,
            format=fmt,
            channel=channel,
            quote_no=self.quote_no or "",
            issued_on=self.issued_on or fallback_issued,
            valid_until=self.valid_until,
            lines=lines,
            stated_subtotal=self.stated_subtotal
            if self.stated_subtotal is not None
            else sum(li.amount for li in lines),
            min_order_qty=self.min_order_qty,
            discount=self.discount,
            shipping=self.shipping,
            delivery=self.delivery,
            requirements=self.requirements,
            options=self.options,
        )


# ---- 値の読み取り ------------------------------------------------------------------

_NUM = re.compile(r"\d+(?:\.\d+)?")


def parse_number(value: str) -> float | None:
    s = unicodedata.normalize("NFKC", value).replace(",", "")
    m = _NUM.search(s)
    return float(m.group()) if m else None


def parse_int(value: str) -> int | None:
    n = parse_number(value)
    return None if n is None else round(n)


_ERA = {"令和": 2018, "平成": 1988}
_EN_MON = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}  # fmt: skip


def dates_in(text: str, ref: date) -> list[date]:
    """文字列の中の絶対日付をすべて読む（西暦・和暦・スラッシュ・年なし・英語）。

    年のない日付（「10月13日」）は ref（発行日）の年とし、ref より 2 か月以上前なら翌年とみなす。
    """
    s = unicodedata.normalize("NFKC", text)
    out: list[date] = []

    def add(y: int, m: int, d: int) -> None:
        with suppress(ValueError):  # 存在しない日付（2 月 30 日など）は読まない
            out.append(date(y, m, d))

    for era, y, m, d in re.findall(r"(令和|平成)(\d{1,2})年(\d{1,2})月(\d{1,2})日", s):
        add(_ERA[era] + int(y), int(m), int(d))
    s2 = re.sub(r"(令和|平成)\d{1,2}年\d{1,2}月\d{1,2}日", "", s)
    for y, m, d in re.findall(r"(\d{4})\s*[年/.-]\s*(\d{1,2})\s*[月/.-]\s*(\d{1,2})", s2):
        add(int(y), int(m), int(d))
    s3 = re.sub(r"\d{4}\s*[年/.-]\s*\d{1,2}\s*[月/.-]\s*\d{1,2}日?", "", s2)
    for m, d in re.findall(r"(\d{1,2})月(\d{1,2})日", s3):
        try:
            guess = date(ref.year, int(m), int(d))
        except ValueError:
            continue
        out.append(guess if guess >= ref - timedelta(days=60) else guess.replace(year=ref.year + 1))
    for mon, d, y in re.findall(r"\b([A-Za-z]{3})[a-z]*\.? (\d{1,2}),? (\d{4})", s):
        if mon.lower() in _EN_MON:
            add(int(y), _EN_MON[mon.lower()], int(d))
    # 日・月・年の順（メールの Date ヘッダ「Tue, 29 Sep 2026」など）
    for d, mon, y in re.findall(r"\b(\d{1,2}) ([A-Za-z]{3})[a-z]*\.? (\d{4})", s):
        if mon.lower() in _EN_MON:
            add(int(y), _EN_MON[mon.lower()], int(d))
    return out


_RELATIVE = re.compile(
    r"(?:発行日|見積日|本日)(?:から|より)\s*(\d+)\s*日|(\d+)\s*日間(?:有効)?|valid for (\d+) days",
    re.IGNORECASE,
)


def relative_days(text: str) -> int | None:
    m = _RELATIVE.search(unicodedata.normalize("NFKC", text))
    if not m:
        return None
    return int(next(g for g in m.groups() if g))


_CORP = re.compile(
    r"株式会社|\(株\)|（株）|有限会社|合同会社|g\.?k\.?|co\.?,? ?ltd\.?|inc\.?|corporation|[\s・,.]",
    re.IGNORECASE,
)


def _corp_key(name: str) -> str:
    return _CORP.sub("", unicodedata.normalize("NFKC", name)).lower()


class SupplierLike(Protocol):
    """仕入先マスタ（YAML の型でも DB の行でもよい）。"""

    code: str
    name: str
    name_en: str | None


@dataclass
class SupplierRef:
    code: str
    name: str
    name_en: str | None


def match_supplier(name: str, suppliers: Sequence[SupplierLike]) -> str | None:
    key = _corp_key(name)
    if not key:
        return None
    for s in suppliers:
        for n in filter(None, [s.name, s.name_en]):
            k = _corp_key(n)
            if k and (k == key or k in key or key in k):
                return s.code
    return None


# ---- LLM の答え → 下書き ----------------------------------------------------------


class _Reader:
    def __init__(self, document_text: str | None) -> None:
        # 原本のテキストを正規化したもの。画像の原本では None（引用を確かめられない）
        self.doc = normalize_for_match(document_text) if document_text is not None else None
        self.sources: dict[str, Source] = {}
        self.issues: list[Issue] = []

    def issue(self, field: str, kind: IssueKind, message: str) -> None:
        self.issues.append(Issue(field=field, kind=kind, message=message))

    def fact(self, raw: Any, field: str, *, key: bool = False) -> tuple[str, str] | None:
        """(value, quote)。見つからなければ None。出所を記録し、引用の実在を確かめる。"""
        if not isinstance(raw, dict) or not raw.get("found"):
            return None
        value, quote = str(raw.get("value", "")).strip(), str(raw.get("quote", "")).strip()
        where = str(raw.get("where", "")).strip()
        verified = None
        if self.doc is not None and quote:
            verified = normalize_for_match(quote) in self.doc
            if not verified and key:
                self.issue(field, "not_in_document", f"原本に「{quote[:40]}」が見つかりません")
        self.sources[field] = Source(quote=quote, where=where, verified=verified)
        return value, quote

    def number(self, raw: Any, field: str, *, key: bool = True) -> int | None:
        got = self.fact(raw, field, key=key)
        if got is None:
            return None
        value, quote = got
        n = parse_number(value) if value else parse_number(quote)
        if n is None:
            if key:
                self.issue(field, "unreadable", "数値として読めません")
            return None
        # 値が引用の中にあるか（全角・桁区切り・小数点以下 0 の違いは吸収）
        q = normalize_for_match(quote)
        digits = f"{n:.2f}".rstrip("0").rstrip(".")
        if quote and key and digits not in q and f"{n:.2f}" not in q:
            self.issue(
                field, "value_not_in_quote", f"{value} が引用「{quote[:40]}」の中にありません"
            )
        return round(n)

    def day(self, raw: Any, field: str, *, ref: date | None, key: bool = False) -> date | None:
        got = self.fact(raw, field, key=key)
        if got is None:
            return None
        value, quote = got
        found = dates_in(quote, ref or date.today())
        try:
            claimed = date.fromisoformat(value) if value else None
        except ValueError:
            claimed = None
        if claimed and (not found or claimed in found):
            return claimed
        if len(found) == 1:
            if claimed and key:
                self.issue(field, "value_not_in_quote", f"{value} と原文の日付が違います")
            return found[0]
        if claimed:
            return claimed
        if key:
            self.issue(field, "unreadable", "日付として読めません")
        return None


def build_draft(
    raw: dict[str, Any],
    *,
    document_text: str | None,
    request_unit: str,
    requirement_ids: list[str],
    suppliers: Sequence[SupplierLike],
    request_quantity: int | None = None,
) -> QuoteDraft:
    r = _Reader(document_text)
    d = QuoteDraft()

    if got := r.fact(raw.get("supplier_name"), "supplier_name"):
        d.supplier_name = got[0] or got[1]
        d.supplier_code = match_supplier(d.supplier_name, suppliers)
        if d.supplier_code is None:
            r.issue(
                "supplier_name",
                "unknown_supplier",
                f"「{d.supplier_name}」は仕入先マスタにありません",
            )
    else:
        r.issue("supplier_name", "unknown_supplier", "発行元が読めません。仕入先を選んでください")
    if got := r.fact(raw.get("quote_no"), "quote_no"):
        d.quote_no = unicodedata.normalize("NFKC", got[0] or got[1])  # 全角の番号も半角にそろえる
    d.issued_on = r.day(raw.get("issued_on"), "issued_on", ref=None)

    # 有効期限：相対の表現ならコードで絶対日付にする
    vu = raw.get("valid_until")
    if isinstance(vu, dict) and vu.get("found") and (n := relative_days(str(vu.get("quote", "")))):
        r.fact(vu, "valid_until", key=True)
        if d.issued_on:
            d.valid_until = d.issued_on + timedelta(days=n)
        else:
            r.issue("valid_until", "unreadable", "発行日が読めないため、有効期限を計算できません")
    else:
        d.valid_until = r.day(vu, "valid_until", ref=d.issued_on, key=True)
    if d.valid_until and d.issued_on and d.valid_until < d.issued_on:
        r.issue("valid_until", "date_order", "有効期限が発行日より前になっています")

    if got := r.fact(raw.get("currency"), "currency"):
        d.currency = (got[0] or "JPY").upper()
    if d.currency != "JPY":
        r.issue("currency", "currency", f"{d.currency} 建ての見積です。円に換算していません")
    if got := r.fact(raw.get("tax_basis"), "tax_basis"):
        d.tax_basis = got[0] if got[0] in ("excluded", "included") else "unknown"  # type: ignore[assignment]

    for i, li in enumerate(raw.get("lines") or []):
        p = f"lines[{i}]"
        desc = r.fact(li.get("description"), f"{p}.description")
        unit = r.fact(li.get("unit"), f"{p}.unit")
        line = DraftLine(
            description=(desc[0] or desc[1]) if desc else "",
            quantity=r.number(li.get("quantity"), f"{p}.quantity"),
            unit=(unit[0] or unit[1]) if unit else "",
            unit_price=r.number(li.get("unit_price"), f"{p}.unit_price"),
            amount=r.number(li.get("amount"), f"{p}.amount"),
        )
        if None in (line.quantity, line.unit_price, line.amount):
            r.issue(p, "unreadable", "明細の単価・数量・金額のどれかが読めません")
        elif line.unit_price * line.quantity != line.amount:  # type: ignore[operator]
            r.issue(p, "line_arithmetic", "単価 × 数量が金額と一致しません")
        # 「1 式」の依頼では、明細ごとの単位が違うのは普通なので比べない
        if line.unit and request_unit != "式" and _unit_key(line.unit) != _unit_key(request_unit):
            r.issue(f"{p}.unit", "unit", f"依頼書は「{request_unit}」、見積は「{line.unit}」です")
        d.lines.append(line)
    if not d.lines:
        r.issue("lines", "unreadable", "明細が読めません")

    d.stated_subtotal = r.number(raw.get("stated_subtotal"), "stated_subtotal")
    d.discount = r.number(raw.get("discount"), "discount") or 0
    d.min_order_qty = r.number(raw.get("min_order_qty"), "min_order_qty")
    # 別の依頼の見積が紛れていないか：依頼の数量の行がなく、最小発注数量のせいでもないなら人に確かめてもらう
    qtys = [li.quantity for li in d.lines if li.quantity is not None]
    if (
        request_quantity
        and qtys
        and request_quantity not in qtys
        and request_unit != "式"  # 一式の依頼は、明細ごとの数量が依頼の数量と一致しない
        and not (
            d.min_order_qty and d.min_order_qty >= request_quantity and d.min_order_qty in qtys
        )
        and not any(i.field.startswith("lines[") and i.kind == "unit" for i in r.issues)
    ):
        r.issue("lines", "quantity",
                f"依頼の数量（{request_quantity}）の行がありません（見積は {'・'.join(map(str, qtys))}）。"
                "別の依頼の見積でないか確かめてください")  # fmt: skip

    d.shipping = _shipping(r, raw.get("shipping") or {})
    d.delivery = _delivery(r, raw.get("delivery") or {}, ref=d.issued_on)

    for i, o in enumerate(raw.get("options") or []):
        name = r.fact(o.get("name"), f"options[{i}].name")
        price = r.number(o.get("unit_price"), f"options[{i}].unit_price")
        qty = r.number(o.get("quantity"), f"options[{i}].quantity", key=False)
        if name and price is not None:
            d.options.append(
                QuoteOption(id=f"opt-{i + 1}", name=name[0] or name[1], unit_price=price,
                            quantity=qty or 1)
            )  # fmt: skip

    reqs = {str(x.get("id")): x for x in raw.get("requirements") or [] if isinstance(x, dict)}
    for rid in requirement_ids:
        x = reqs.get(rid)
        if x is None:
            d.requirements[rid] = "unknown"
            continue
        r.fact(x.get("evidence"), f"requirements.{rid}")
        status = x.get("status")
        if status == "option":
            opt = _find_option(d.options, str(x.get("option_name", "")))
            if opt is None:
                r.issue(
                    f"requirements.{rid}",
                    "option_link",
                    "条件を満たすオプションが見積の中に見つかりません",
                )
                d.requirements[rid] = "unknown"
            else:
                d.requirements[rid] = f"option:{opt.id}"
        elif status in ("base", "unsatisfiable", "unknown"):
            d.requirements[rid] = str(status)
        else:
            d.requirements[rid] = "unknown"

    d.other_notes = [str(n.get("text", "")) for n in raw.get("other_notes") or [] if n.get("text")]

    # 「税込」と読んだのに、原本に小計の約 1 割の消費税の行がある：明細は税抜なので換算しない
    if d.tax_basis == "included" and _has_separate_tax(document_text, d.stated_subtotal):
        d.tax_basis = "excluded"
        r.issue(
            "tax_basis", "tax_conflict", "原本に消費税の行があるため、金額は税抜として扱いました"
        )
    # 税込でだけ書かれた見積：税抜に換算する（1 円未満切り捨て）
    if d.tax_basis == "included":
        _to_tax_excluded(d)
        r.issue("tax_basis", "tax_converted", "税込の金額を税抜に換算しました（1 円未満切り捨て）")

    d.sources, d.issues = r.sources, r.issues
    return d


def _unit_key(u: str) -> str:
    return unicodedata.normalize("NFKC", u).strip().split("(")[0].split("（")[0]


def _find_option(options: list[QuoteOption], name: str) -> QuoteOption | None:
    key = normalize_for_match(name)
    if not key:
        return None
    for o in options:
        k = normalize_for_match(o.name)
        if k == key or k in key or key in k:
            return o
    return None


def _shipping(r: _Reader, raw: dict[str, Any]) -> Shipping:
    mode = raw.get("mode")
    r.fact(raw.get("evidence"), "shipping", key=mode != "unspecified")
    if mode == "included":
        return ShippingIncluded(mode="included")
    if mode == "separate":
        amount = r.number(raw.get("amount"), "shipping.amount")
        if amount is None:
            r.issue("shipping.amount", "unreadable", "送料が別途ですが、金額が読めません")
            return ShippingUnspecified(mode="unspecified")
        return ShippingSeparate(mode="separate", amount=amount)
    if mode == "free_over":
        threshold = r.number(raw.get("threshold"), "shipping.threshold")
        if threshold is None:
            r.issue("shipping.threshold", "unreadable", "送料無料になる金額が読めません")
            return ShippingUnspecified(mode="unspecified")
        amount = r.number(raw.get("amount"), "shipping.amount", key=False) or 0
        return ShippingFreeOver(mode="free_over", threshold=threshold, amount=amount)
    return ShippingUnspecified(mode="unspecified")


_SHIP_WORDS = re.compile(r"出荷|発送|ship", re.IGNORECASE)
_ARRIVE_WORDS = re.compile(r"着|納品|deliver|arriv", re.IGNORECASE)


def _delivery(r: _Reader, raw: dict[str, Any], *, ref: date | None) -> Delivery:
    kind = raw.get("kind")
    ev = r.fact(raw.get("evidence"), "delivery", key=kind != "unspecified")
    if kind in ("arrival", "shipment"):
        day = r.day(raw.get("date"), "delivery.date", ref=ref, key=True)
        if day is None:
            r.issue("delivery.date", "unreadable", "納期の日付が読めません")
            return DeliveryUnspecified(kind="unspecified", text=ev[1] if ev else None)
        text = ev[1] if ev else ""
        if kind == "arrival" and _SHIP_WORDS.search(text) and not _ARRIVE_WORDS.search(text):
            r.issue("delivery", "delivery_kind", "原文は出荷日のようです。着荷日か確かめてください")
        if kind == "shipment" and _ARRIVE_WORDS.search(text) and not _SHIP_WORDS.search(text):
            r.issue("delivery", "delivery_kind", "原文は着荷日のようです。出荷日か確かめてください")
        if kind == "arrival":
            return DeliveryArrival(kind="arrival", date=day)
        return DeliveryShipment(kind="shipment", date=day)
    return DeliveryUnspecified(kind="unspecified", text=ev[1] if ev else None)


def _to_tax_excluded(d: QuoteDraft) -> None:
    def ex(n: int | None) -> int | None:
        return None if n is None else n * 10 // 11

    for li in d.lines:
        li.unit_price, li.amount = ex(li.unit_price), ex(li.amount)
    d.stated_subtotal = ex(d.stated_subtotal)
    d.discount = ex(d.discount) or 0
    d.options = [o.model_copy(update={"unit_price": ex(o.unit_price)}) for o in d.options]
    if isinstance(d.shipping, ShippingSeparate):
        d.shipping = ShippingSeparate(mode="separate", amount=ex(d.shipping.amount) or 0)


def _has_separate_tax(document_text: str | None, subtotal: int | None) -> bool:
    """「消費税」の近くに、小計の 10% 前後の金額が書かれているか。"""
    if document_text is None or not subtotal:
        return False
    text = unicodedata.normalize("NFKC", document_text)
    want = subtotal // 10
    # Excel では「消費税」と金額が隣のセル（次の行）になるので、次の行までを見る
    for m in re.finditer(r"消費税[^\n]{0,24}(?:\n[^\n]{0,24})?", text):
        for n in re.findall(r"\d[\d,]*", m.group()):
            if abs(int(n.replace(",", "")) - want) <= 1:
                return True
    return False
