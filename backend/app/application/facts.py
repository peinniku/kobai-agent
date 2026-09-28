"""申請書の事実の一覧（docs/m4_application.md §3.1）。

判定結果から、番号付きの事実（F1, F2, …）を作る。申請書エージェントはこの一覧にある
事実だけを使って書き、文ごとに番号で引用する。検証（R-D1）もこの一覧と照らし合わせる。
差額・日数・超過額などの数字は、ここでコードが計算しておく（LLM に計算させない）。
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass, field
from datetime import date

from app.domain.calendar import business_days_between
from app.domain.rules import PRICE_TOLERANCE, CaseEvaluation, CaseInput, Priority, QuoteEvaluation

WEEKDAY = "月火水木金土日"


def md(d: date) -> str:
    return f"{d.month}/{d.day}（{WEEKDAY[d.weekday()]}）"


def yen(n: int) -> str:
    return f"{n:,}円"


def pct(part: int, whole: int) -> str:
    """率は AI に計算させず、ここで出す（小数 1 桁）。基準は安い方の額にそろえる（同じ差額が 2 つの率にならない）。"""
    return f"{abs(part) / whole * 100:.1f}%"


def short_name(name: str) -> str:
    """法人格を外した社名（本文では「アオバ情報システム」のように書いてよい）。"""
    for w in ("株式会社", "合同会社", "有限会社"):
        name = name.replace(w, "")
    return name.strip()


@dataclass(frozen=True)
class Fact:
    id: str  # F1, F2, …
    key: str  # 意味の名前（検証で「この理由にはこの事実」を確かめるのに使う）
    text: str  # そのまま読める 1 文
    quote_id: str | None = None  # どの見積の事実か（画面で比較表・原本へたどる）
    field: str | None = None  # 比較表の行（cost / budget / arrival / supplier / requirement）


@dataclass
class FactSheet:
    facts: list[Fact] = field(default_factory=list)
    chosen: str | None = None
    priority: Priority = "cost"
    suppliers: dict[str, str] = field(default_factory=dict)  # 見積 id → 社名
    # 選ばなかった見積ごとの「決め手」の事実（規程の不適合、選定先より高い・遅い）。空なら事実に決め手がない
    basis: dict[str, list[str]] = field(default_factory=dict)
    # 規程が求める理由のうち、事実だけで書けるもの（それ以外は担当者の判断が要る）
    factual_reasons: set[str] = field(default_factory=set)

    def add(self, key: str, text: str, quote_id: str | None = None, fld: str | None = None) -> Fact:
        f = Fact(f"F{len(self.facts) + 1}", key, text, quote_id, fld)
        self.facts.append(f)
        return f

    def by_key(self, key: str) -> Fact | None:
        return next((f for f in self.facts if f.key == key), None)

    def get(self, fid: str) -> Fact | None:
        return next((f for f in self.facts if f.id == fid), None)

    def prompt_text(self) -> str:
        return "\n".join(f"{f.id}  {f.text}" for f in self.facts)

    def digest(self) -> str:
        """書いたときの事実が変わったかを見分けるための指紋。"""
        body = json.dumps([asdict(f) for f in self.facts], ensure_ascii=False, sort_keys=True)
        return hashlib.sha256(body.encode()).hexdigest()


def _quote_facts(
    sheet: FactSheet,
    c: CaseInput,
    e: QuoteEvaluation,
    chosen: QuoteEvaluation | None,
    recommended: str | None = None,
    priority: str = "cost",
) -> None:
    name = c.suppliers[e.supplier].name
    sup = c.suppliers[e.supplier]
    q = e.quote_id
    req = c.request
    prefix = "chosen" if chosen is not None and q == chosen.quote_id else q
    basis: list[str] = []

    sheet.add(
        f"{prefix}.supplier",
        f"{name}：評価 {sup.rank}・納期遵守率 {sup.on_time_rate}%",
        q,
        "supplier",
    )
    if e.total is not None:
        parts = "、".join(f"{i.label} {yen(i.amount)}" for i in e.breakdown if i.amount)
        sheet.add(f"{prefix}.total", f"{name}の総調達コスト {yen(e.total)}（{parts}）", q, "cost")
    else:
        sheet.add(
            f"{prefix}.total",
            f"{name}の総調達コストは未確定（分かっている額で {yen(e.total_lower_bound)} 以上）",
            q,
            "cost",
        )
    if e.order_quantity > req.quantity:
        sheet.add(
            f"{prefix}.order_quantity",
            f"{name}は最小発注数量のため {e.order_quantity:,} {req.unit}で発注（依頼は {req.quantity:,} {req.unit}）",
            q,
            "cost",
        )
    if e.arrival:
        # 日数は営業日で数える（デモで日付を写しても変わらない。第 11 条も営業日で数える）
        days = business_days_between(e.arrival, req.desired_date)
        if days > 0:
            when = f"希望納期 {md(req.desired_date)} の {days} 営業日前"
        elif days == 0:
            when = f"希望納期 {md(req.desired_date)} と同じ日"
        else:
            when = f"希望納期 {md(req.desired_date)} より {-days} 営業日遅い"
        sheet.add(f"{prefix}.arrival", f"{name}の着荷予定 {md(e.arrival)}（{when}）", q, "arrival")
    # 規程で引っかかったこと（不適合・要確認・情報不足）は、判定の文をそのまま事実にする
    for f in e.findings.values():
        if f.result in ("fail", "warn", "missing"):
            # 第 14 条は基準（標準単価の 120%）も事実に含める（「120% を超える」と書けるように）
            limit = f"、基準は標準単価の {PRICE_TOLERANCE:.0%}" if f.rule_id == "R-B4" else ""
            fact = sheet.add(
                f"{prefix}.{f.rule_id}",
                f"{name}：{_plain(f.message)}{limit}（{f.article}）",
                q,
                _field_of(f.rule_id),
            )
            if f.result == "fail" and chosen is not None and q != chosen.quote_id:
                basis.append(fact.id)
    # 選んだ見積との比べ（非選定理由の材料）
    if chosen is not None and q != chosen.quote_id:
        if e.total is not None and chosen.total is not None and e.total != chosen.total:
            diff = e.total - chosen.total
            word = "高い" if diff > 0 else "安い"
            fact = sheet.add(
                f"{q}.vs_chosen.total",
                f"{name}は選定先より {yen(abs(diff))}（{pct(diff, min(e.total, chosen.total))}）{word}",
                q,
                "cost",
            )
            # 見積書の金額だけなら選定先より安く見えるのに、揃えると高い（論証の要点）
            if diff > 0 and e.headline < chosen.headline:
                adds = "、".join(
                    f"{i.label} {yen(i.amount)}"
                    for i in e.breakdown[1:]
                    if i.amount and i.amount > 0
                )
                body = e.breakdown[0].amount or 0
                if body != e.headline and adds:
                    how = f"最小発注数量のため本体が {yen(body)} になり、{adds}を加えると"
                elif body != e.headline:
                    how = "最小発注数量のため"
                else:
                    how = f"{adds}を加えると"
                sheet.add(
                    f"{q}.headline",
                    f"{name}の見積書の金額は {yen(e.headline)}で選定先の {yen(chosen.headline)} より安いが、"
                    f"{how}総調達コストは {yen(e.total)}",
                    q,
                    "cost",
                )
            if diff > 0:
                basis.append(fact.id)
        if e.arrival and chosen.arrival and e.arrival != chosen.arrival:
            d = business_days_between(chosen.arrival, e.arrival)
            word = "遅い" if d > 0 else "早い"
            fact = sheet.add(
                f"{q}.vs_chosen.arrival",
                f"{name}の着荷は選定先より {abs(d)} 営業日{word}",
                q,
                "arrival",
            )
            if d > 0:
                basis.append(fact.id)
        # 推薦を退けて別の会社を選んだとき、推薦の見積を選ばない決め手は、規程の不適合と、
        # 優先条件の軸（コスト優先なら総額、納期優先なら着荷）で推薦の方が劣ることだけ。
        # それ以外の差（納期優先なのに安さで退けた等）は、担当者の判断になる
        if q == recommended:
            axis = f"{q}.vs_chosen.{'arrival' if priority == 'delivery' else 'total'}"
            basis = [
                f.id for f in sheet.facts
                if f.id in basis and f.quote_id == q and (".R-" in f.key or f.key == axis)
            ]  # fmt: skip
        sheet.basis[q] = basis


def _plain(message: str) -> str:
    """判定の文から、画面向けの言い回し（「申請書に理由が必要です」など）と句点を外す。"""
    for tail in ("。申請書に理由が必要です", "。特命理由を記載します", "。照会して確認します"):
        message = message.replace(tail, "")
    return message.replace("。", "、").rstrip("、")


def _field_of(rule_id: str) -> str:
    return {
        "R-A5": "budget", "R-B1": "supplier", "R-B2": "supplier", "R-B3": "arrival",
        "R-B8": "requirement", "R-B4": "cost", "R-B5": "cost", "R-B6": "other",
        "R-B7": "other", "R-B9": "cost",
    }.get(rule_id, "other")  # fmt: skip


def build_facts(c: CaseInput, ev: CaseEvaluation) -> FactSheet:
    req = c.request
    sheet = FactSheet(chosen=ev.chosen, priority=ev.recommendation.priority)
    sheet.suppliers = {q.id: c.suppliers[q.supplier].name for q in c.quotes}
    chosen = ev.quotes.get(ev.chosen) if ev.chosen else None

    label = "納期優先" if ev.recommendation.priority == "delivery" else "コスト優先"
    sheet.add(
        "priority",
        f"依頼の優先条件：{label}"
        + (f"（依頼書：{'、'.join(req.priorities)}）" if req.priorities else ""),
    )
    sheet.add(
        "request",
        f"依頼：{req.quantity:,} {req.unit}、予算 {yen(req.budget_amount)}、希望納期 {md(req.desired_date)}",
    )
    if req.requirements:
        sheet.add("requirements", "必須条件：" + "、".join(r.text for r in req.requirements))
    if req.note:
        sheet.add("request.note", f"依頼の補足：{req.note.rstrip('。')}")

    if chosen is not None:
        _quote_facts(sheet, c, chosen, chosen)
        if chosen.total is not None:
            left = req.budget_amount - chosen.total
            sheet.add(
                "chosen.budget",
                f"選定先は予算内（残り {yen(left)}）"
                if left >= 0
                else f"選定先は予算を {yen(-left)} 超過",
                chosen.quote_id,
                "budget",
            )
        if ev.chosen == ev.recommendation.quote_id:
            sheet.add("chosen.recommended", "選定先はシステムの推薦と同じ")
        else:
            sheet.add("chosen.not_recommended", "選定先はシステムの推薦と異なる（担当者の判断）")

    # 第 14 条（標準単価の 120% 超）のとき：依頼数量あたりの費用を見積ごとに並べる（担当者が理由を書く材料）
    if (
        chosen is not None
        and chosen.findings.get("R-B4")
        and chosen.findings["R-B4"].result == "warn"
    ):
        for e in ev.quotes.values():
            if e.total is not None and (e.eligible or e.quote_id == chosen.quote_id):
                key = "chosen" if e.quote_id == chosen.quote_id else e.quote_id
                per = e.total / req.quantity
                sheet.add(
                    f"{key}.per_needed",
                    f"{sheet.suppliers[e.quote_id]}の、依頼数量 {req.quantity:,} {req.unit}あたりの費用は"
                    f" 1 {req.unit} {per:,.1f}円（総調達コスト {yen(e.total)}÷{req.quantity:,}）",
                    e.quote_id,
                    "cost",
                )

    # 最安（規程を満たす見積のうち総調達コストが最も低いもの）
    cheapest_id = ev.recommendation.cheapest_quote_id
    if cheapest_id and chosen is not None and cheapest_id != chosen.quote_id:
        ch = ev.quotes[cheapest_id]
        # 第 13 条 3 項：納期優先で、選定先が最安より早く着くなら、事実だけで理由になる
        if (
            ev.recommendation.priority == "delivery"
            and ch.arrival and chosen.arrival and chosen.arrival < ch.arrival
        ):  # fmt: skip
            sheet.factual_reasons.add("A13-3")
        # 選定先の方が安い（規程を満たさない見積を理由を付けて選んだ）ときは「最安ではない」にならない
        if ch.total is not None and chosen.total is not None and chosen.total > ch.total:
            name = sheet.suppliers[cheapest_id]
            sheet.add(
                "cheapest",
                f"規程を満たす見積の最安は{name}の {yen(ch.total)}で、選定先はこれより {yen(chosen.total - ch.total)}（{pct(chosen.total - ch.total, ch.total)}）高い",
                cheapest_id,
                "cost",
            )

    for e in ev.quotes.values():
        if chosen is None or e.quote_id != chosen.quote_id:
            _quote_facts(
                sheet, c, e, chosen, ev.recommendation.quote_id, ev.recommendation.priority
            )

    for f in ev.case_findings.values():
        if f.result == "warn":
            sheet.add(f"case.{f.rule_id}", f"{_plain(f.message)}（{f.article}）")
    if ev.decision_amount is not None and ev.approval_route:
        sheet.add("decision", f"決裁の基準額 {yen(ev.decision_amount)}")
    return sheet
