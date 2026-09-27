"""理想の読み取り手（oracle）：正解の YAML から、「完璧な LLM ならこう答える」を作る。

- 値は原本に書かれたとおり（税込の原本なら税込）。引用は原本の行をそのまま使う。
- 検証・正規化・判定がこの答えから正解を再現できるかを、API キーなしで確かめられる。
- 評価では、実際のモデルの成績を並べる基準線にもなる。
"""

from __future__ import annotations

from datetime import date
from typing import Any

from app.domain.loader import World
from app.domain.schema import CaseFile, Quote
from app.ingest.preprocess import DocumentView, normalize_for_match

_EN = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


def _date_forms(d: date) -> list[str]:
    return [
        f"{d.year}年{d.month}月{d.day}日",
        f"令和{d.year - 2018}年{d.month}月{d.day}日",
        f"{d.year}/{d.month:02d}/{d.day:02d}",
        f"{_EN[d.month - 1]} {d.day}, {d.year}",
        f"{d.month}月{d.day}日",
        f"{d.day} {_EN[d.month - 1]} {d.year}",
    ]


def _num_forms(n: int, usd: bool) -> list[str]:
    return [f"{n:,}.00", f"{n:,}"] if usd else [f"{n:,}", str(n)]


class _Finder:
    def __init__(self, view: DocumentView) -> None:
        self.view = view

    def find(self, candidates: list[str], near: str | None = None) -> tuple[str, str]:
        """候補のどれかを含む行（near があればそれも含む行を優先）を、引用と位置として返す。"""
        if self.view.kind == "image":
            return candidates[0], ""
        keys = [normalize_for_match(c) for c in candidates if c]
        segs = self.view.segments
        if near:
            nk = normalize_for_match(near)
            segs = sorted(segs, key=lambda s: nk not in normalize_for_match(s.text))
        for s in segs:
            t = normalize_for_match(s.text)
            if any(k and k in t for k in keys):
                return s.text, s.loc
        raise LookupError(f"原本に見つかりません: {candidates}")

    def maybe(self, value: str, candidates: list[str]) -> dict[str, Any]:
        """原本に書かれていれば事実として、なければ「見つからない」として答える。"""
        try:
            return _fact(value, *self.find(candidates))
        except LookupError:
            return NOT_FOUND


def _fact(value: str, quote: str, where: str) -> dict[str, Any]:
    return {"found": True, "value": value, "quote": quote, "where": where}


NOT_FOUND = {"found": False, "value": "", "quote": "", "where": ""}


def oracle_answer(world: World, case: CaseFile, quote: Quote, view: DocumentView) -> dict[str, Any]:
    hints = quote.document.model_dump() if quote.document else {}
    usd = hints.get("currency") == "USD"
    included = hints.get("tax_display") == "included"
    f = _Finder(view)

    def shown(n: int) -> int:
        return n * 11 // 10 if included else n

    def num(n: int, near: str | None = None) -> dict[str, Any]:
        q, w = f.find(_num_forms(n, usd), near)
        return _fact(str(n), q, w)

    def day(d: date, near: str | None = None) -> dict[str, Any]:
        q, w = f.find(_date_forms(d), near)
        return _fact(d.isoformat(), q, w)

    sup = world.supplier(quote.supplier)
    name_q, name_w = f.find([sup.name, sup.name_en or ""])
    remarks = hints.get("remarks", [])
    relative = next((r for r in remarks if "日間" in r or "valid for" in r), None)
    if quote.valid_until is None:
        valid = NOT_FOUND
    elif relative:
        q, w = f.find([relative])
        valid = _fact("", q, w)
    else:
        valid = day(quote.valid_until, near="有効期限")

    unit = hints.get("unit") or case.request.unit
    lines = []
    for li in quote.lines:
        dq, dw = f.find([li.description[:12]])
        try:
            uq, uw = f.find([unit], near=li.description[:6])
            unit_fact = _fact(unit, uq, uw)
        except LookupError:
            unit_fact = NOT_FOUND
        lines.append(
            {
                "description": _fact(li.description, dq, dw),
                "quantity": num(li.quantity, near=li.description[:6]),
                "unit": unit_fact,
                "unit_price": num(shown(li.unit_price), near=li.description[:6]),
                "amount": num(shown(li.amount), near=li.description[:6]),
            }
        )

    sh = quote.shipping
    ship_words = ["送料", "配送料", "運賃", "Shipping"]
    shipping: dict[str, Any] = {
        "mode": sh.mode,
        "amount": NOT_FOUND,
        "threshold": NOT_FOUND,
        "evidence": NOT_FOUND,
    }
    if sh.mode != "unspecified":
        q, w = f.find(ship_words)
        shipping["evidence"] = _fact("", q, w)
    if sh.mode == "separate":
        # 送料の金額は「送料」「運賃」などが書かれた行から引く
        text = normalize_for_match(view.plain_text())
        word = next((x for x in ship_words if normalize_for_match(x) in text), None)
        shipping["amount"] = num(sh.amount, near=word)
    if sh.mode == "free_over":
        shipping["threshold"] = num(sh.threshold, near="送料")

    dv = quote.delivery
    if dv.kind == "unspecified":
        q, w = f.find([dv.text or "別途", "納期"])
        delivery = {"kind": "unspecified", "date": NOT_FOUND, "evidence": _fact("", q, w)}
    else:
        dfact = day(dv.date, near="納期")
        delivery = {
            "kind": dv.kind,
            "date": dfact,
            "evidence": _fact("", dfact["quote"], dfact["where"]),
        }

    options = []
    for o in quote.options:
        nq, nw = f.find([o.name, o.name[:6]])
        options.append(
            {
                "name": _fact(o.name, nq, nw),
                "unit_price": num(shown(o.unit_price), near=o.name[:4]),
                "quantity": _fact(str(o.quantity), nq, nw),
            }
        )

    reqs = []
    for r in case.request.requirements:
        v = quote.requirements.get(r.id, "unknown")
        status, option_name = v, ""
        if v.startswith("option:"):
            status = "option"
            option_name = next(o.name for o in quote.options if o.id == v.split(":", 1)[1])
        reqs.append(
            {"id": r.id, "status": status, "option_name": option_name, "evidence": NOT_FOUND}
        )

    subtotal = num(shown(quote.stated_subtotal), near="小計")
    return {
        "supplier_name": _fact(sup.name_en if usd and sup.name_en else sup.name, name_q, name_w),
        "quote_no": _fact(quote.quote_no, *f.find([quote.quote_no])),
        "issued_on": day(quote.issued_on),
        "valid_until": valid,
        "currency": f.maybe("USD" if usd else "JPY", ["US$"] if usd else ["円", "JPY", "¥"]),
        "tax_basis": f.maybe(
            "included" if included else "excluded",
            ["税込", "消費税込"] if included else ["税抜", "消費税", "excluding"],
        ),
        "lines": lines,
        "stated_subtotal": subtotal,
        "discount": num(shown(quote.discount), near="値引") if quote.discount else NOT_FOUND,
        "shipping": shipping,
        "delivery": delivery,
        "min_order_qty": num(quote.min_order_qty, near="最小ロット")
        if quote.min_order_qty
        else NOT_FOUND,
        "options": options,
        "requirements": reqs,
        "other_notes": [],
    }
