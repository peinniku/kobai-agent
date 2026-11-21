"""購買管理規程の判定エンジン（docs/domain/04_rules.md）。

決定論：同じ入力なら必ず同じ結果。DB にも LLM にも依存しない純粋な関数だけで書く。
LLM が関わるのは入力（見積の読み取り値・必須条件の充足）までで、判定はここが行う。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Literal

from app.domain.calendar import add_business_days
from app.domain.schema import ApprovalTier, PurchaseRequest, Quote

Result = Literal["pass", "warn", "fail", "missing", "out_of_scope", "na"]
Priority = Literal["cost", "delivery"]

# 規程の数値（条文と同じ値。変えるときは 02_regulation.md も直す）
SCOPE_UNIT_PRICE = 300_000  # 第 2 条 2 項二
ON_TIME_THRESHOLD = 85  # 第 10 条
PRICE_TOLERANCE = 1.2  # 第 14 条
MOQ_SURPLUS_LIMIT = 0.5  # 第 15 条 2 項
SPLIT_WINDOW_DAYS = 30  # 第 16 条 2 項
SHIPMENT_TO_ARRIVAL_BUSINESS_DAYS = 2  # 第 11 条 2 項
# 理由を付けて上書きできる不適合（第 10 条：調達部長の承認、第 11 条：依頼部門の了承）
OVERRIDABLE = frozenset({"R-B2", "R-B3"})
SUPPLY_HEAD_TIER = "T2"  # 調達部長（第 10 条の上書きの承認者）


@dataclass(frozen=True)
class RuleInfo:
    id: str
    article: str
    title: str
    level: Literal["case", "quote"]


RULES: tuple[RuleInfo, ...] = (
    RuleInfo("R-A1", "第2条", "対象範囲", "case"),
    RuleInfo("R-A2", "第7条", "相見積", "case"),
    RuleInfo("R-A4", "第16条", "分割発注", "case"),
    RuleInfo("R-A5", "第12条", "予算", "quote"),
    RuleInfo("R-B1", "第6条", "取引先", "quote"),
    RuleInfo("R-B2", "第10条", "仕入先評価", "quote"),
    RuleInfo("R-B3", "第11条", "納期", "quote"),
    RuleInfo("R-B4", "第14条", "価格の妥当性", "quote"),
    RuleInfo("R-B5", "第15条", "最小発注数量", "quote"),
    RuleInfo("R-B6", "第8条", "記載事項", "quote"),
    RuleInfo("R-B7", "第8条3項", "有効期限", "quote"),
    RuleInfo("R-B8", "第9条", "必須条件", "quote"),
    RuleInfo("R-B9", "第8条4項", "金額の整合", "quote"),
)
RULE_BY_ID = {r.id: r for r in RULES}
QUOTE_RULES = tuple(r.id for r in RULES if r.level == "quote")


# ---- 入力 ----------------------------------------------------------------


@dataclass(frozen=True)
class SupplierFacts:
    code: str
    name: str
    status: Literal["active", "suspended"]
    categories: frozenset[str]
    rank: Literal["A", "B", "C", "D"]
    on_time_rate: int


@dataclass(frozen=True)
class RelatedCase:
    """分割発注（第 16 条）の合算相手になりうる案件。"""

    case_no: str
    department: str
    category: str
    created_on: date
    amount: int


@dataclass(frozen=True)
class CaseInput:
    case_no: str
    department: str
    created_on: date
    request: PurchaseRequest
    quotes: list[Quote]
    suppliers: dict[str, SupplierFacts]
    standard_unit_price: int | None
    approval_tiers: list[ApprovalTier]
    related_cases: list[RelatedCase] = field(default_factory=list)
    # 人の選択（04_rules §7）：発注先の見積（未選択なら推薦で判定）と、見積ごとに付けた任意オプション
    selected: str | None = None
    optional: dict[str, frozenset[str]] = field(default_factory=dict)


# ---- 出力 ----------------------------------------------------------------


@dataclass(frozen=True)
class Finding:
    rule_id: str
    result: Result
    message: str

    @property
    def article(self) -> str:
        return RULE_BY_ID[self.rule_id].article

    @property
    def title(self) -> str:
        return RULE_BY_ID[self.rule_id].title


@dataclass(frozen=True)
class CostItem:
    label: str
    amount: int | None  # None＝未確認


@dataclass(frozen=True)
class QuoteEvaluation:
    quote_id: str
    supplier: str
    headline: int  # 見積書に書かれた金額（本体の小計）
    order_quantity: int
    breakdown: list[CostItem]
    total: int | None
    total_lower_bound: int
    arrival: date | None
    missing_fields: list[str]
    findings: dict[str, Finding]

    @property
    def eligible(self) -> bool:
        return all(f.result not in ("fail", "missing") for f in self.findings.values())

    @property
    def selectable(self) -> bool:
        """人が発注先に選べるか。規程を満たすか、理由を付けて上書きできる不適合だけのもの
        （第 10 条の評価基準未満、第 11 条の納期遅れ）。情報不足は照会で確かめてから。"""
        bad = {r for r, f in self.findings.items() if f.result in ("fail", "missing")}
        return bad <= OVERRIDABLE and all(self.findings[r].result == "fail" for r in bad)

    @property
    def blocked_only_by_missing(self) -> bool:
        results = {f.result for f in self.findings.values()}
        return "missing" in results and "fail" not in results


@dataclass(frozen=True)
class Recommendation:
    quote_id: str | None
    total: int | None
    hold: bool
    out_of_scope: bool
    reason: str
    priority: Priority = "cost"
    cheapest_quote_id: str | None = None  # 規程を満たす見積のうち総調達コスト最安
    premium: int = 0  # 推薦が最安より高い額（第 13 条 3 項の理由の材料）


@dataclass(frozen=True)
class RequiredReason:
    """申請書に書かなければならない理由（第 17 条四）。"""

    code: str  # 第 7 条 2 項なら "A7-2" など
    article: str
    label: str


@dataclass(frozen=True)
class CaseEvaluation:
    judge_date: date
    quotes: dict[str, QuoteEvaluation]
    case_findings: dict[str, Finding]
    recommendation: Recommendation
    decision_amount: int | None
    tier: str | None
    aggregation: tuple[list[str], int] | None  # (合算した案件, 合算額)
    headline_cheapest: str | None
    # 発注先（人が選んだ見積。未選択なら推薦）と、その選択で申請書に必要な理由・決裁ルート
    chosen: str | None = None
    required_reasons: list[RequiredReason] = field(default_factory=list)
    approval_route: list[str] = field(default_factory=list)  # 決裁区分の並び（例：["T1", "T2"]）


# ---- 見積ごとの計算 -------------------------------------------------------


def _yen(n: int) -> str:
    return f"{n:,}円"


def _tier_for(amount: int, tiers: list[ApprovalTier]) -> str:
    for t in tiers:
        if amount >= t.min and (t.max is None or amount < t.max):
            return t.tier
    raise ValueError(f"決裁区分が見つかりません: {amount}")


def _evaluate_quote(q: Quote, c: CaseInput, judge_date: date) -> QuoteEvaluation:
    req = c.request
    sup = c.suppliers[q.supplier]
    findings: dict[str, Finding] = {}

    def put(rule: str, result: Result, message: str) -> None:
        findings[rule] = Finding(rule, result, message)

    # 本体（第 15 条：最小発注数量なら発注数量まで引き上げる）
    lines_sum = sum(line.unit_price * line.quantity for line in q.lines)
    single = len(q.lines) == 1 and not q.lines_are_set
    order_qty = q.lines[0].quantity if single else req.quantity
    body = lines_sum
    if single and q.min_order_qty and q.min_order_qty > order_qty:
        order_qty = q.min_order_qty
        body = q.lines[0].unit_price * order_qty

    breakdown = [CostItem("本体", body)]
    unknown = False

    # 必須条件（第 9 条）
    options = {o.id: o for o in q.options}
    unsatisfiable, not_known = [], []
    for r in req.requirements:
        v = q.requirements.get(r.id, "unknown")
        if v.startswith("option:"):
            o = options[v.removeprefix("option:")]
            breakdown.append(CostItem(o.name, o.unit_price * o.quantity))
        elif v == "unsatisfiable":
            unsatisfiable.append(r.text)
        elif v == "unknown":
            not_known.append(r.text)
    if unsatisfiable:
        put("R-B8", "fail", f"必須条件を満たせません：{'、'.join(unsatisfiable)}")
    elif not_known:
        unknown = True
        put("R-B8", "missing", f"必須条件を満たすか分かりません：{'、'.join(not_known)}")
    else:
        added = [i.label for i in breakdown[1:]]
        put(
            "R-B8",
            "pass",
            f"必須条件はすべて満たしています（{'、'.join(added)}を加算）"
            if added
            else "必須条件はすべて本体で満たしています",
        )

    # 任意オプション（必須条件に要らないもの）：人が付けたときだけ加算する
    required_options = {
        v.removeprefix("option:") for v in q.requirements.values() if v.startswith("option:")
    }
    for oid in sorted(c.optional.get(q.id, frozenset()) - required_options):
        if o := options.get(oid):
            breakdown.append(CostItem(f"{o.name}（任意）", o.unit_price * o.quantity))

    # 送料
    s = q.shipping
    if s.mode == "included":
        breakdown.append(CostItem("送料", 0))
    elif s.mode == "separate":
        breakdown.append(CostItem("送料", s.amount))
    elif s.mode == "free_over":
        breakdown.append(CostItem("送料", 0 if body >= s.threshold else s.amount))
    else:
        unknown = True
        breakdown.append(CostItem("送料", None))

    if q.discount:
        breakdown.append(CostItem("値引", -q.discount))

    known = sum(i.amount for i in breakdown if i.amount is not None)
    total = None if unknown else known

    # R-B6 記載事項（第 8 条 1・2 項）
    missing = []
    if q.delivery.kind == "unspecified":
        missing.append("delivery")
    if s.mode == "unspecified":
        missing.append("shipping")
    if q.valid_until is None:
        missing.append("valid_until")
    labels = {"delivery": "納期", "shipping": "送料の扱い", "valid_until": "有効期限"}
    if missing:
        put(
            "R-B6",
            "missing",
            f"{'・'.join(labels[m] for m in missing)}の記載がありません。照会して確認します",
        )
    else:
        put("R-B6", "pass", "必須の記載事項がそろっています")

    # R-B1 取引先（第 6 条）
    if sup.status == "suspended":
        put("R-B1", "fail", f"{sup.name}は取引停止中です")
    elif req.category not in sup.categories:
        put("R-B1", "fail", f"{sup.name}の取扱品類に含まれていません")
    else:
        put("R-B1", "pass", "取引中の取引先で、品類も扱っています")

    # R-B2 仕入先評価（第 10 条）
    if sup.on_time_rate < ON_TIME_THRESHOLD or sup.rank == "D":
        put(
            "R-B2",
            "fail",
            f"納期遵守率 {sup.on_time_rate}%・評価 {sup.rank}（基準 {ON_TIME_THRESHOLD}% 以上）",
        )
    else:
        put("R-B2", "pass", f"納期遵守率 {sup.on_time_rate}%・評価 {sup.rank}")

    # R-B3 納期（第 11 条）
    arrival: date | None
    d = q.delivery
    if d.kind == "unspecified":
        arrival = None
        put("R-B3", "missing", f"納期が「{d.text or '記載なし'}」のため判定できません")
    else:
        arrival = (
            d.date
            if d.kind == "arrival"
            else add_business_days(d.date, SHIPMENT_TO_ARRIVAL_BUSINESS_DAYS)
        )
        late = arrival > req.desired_date
        if late:
            put(
                "R-B3",
                "fail",
                f"着荷 {arrival:%-m/%-d} が希望納期 {req.desired_date:%-m/%-d} を過ぎます",
            )
        elif d.kind == "shipment":
            put(
                "R-B3",
                "warn",
                f"出荷日 {d.date:%-m/%-d} のみの記載。2 営業日後の {arrival:%-m/%-d} 着とみなし、着荷日を確認します",
            )
        else:
            put("R-B3", "pass", f"着荷 {arrival:%-m/%-d}（希望 {req.desired_date:%-m/%-d}）")

    # R-B4 価格の妥当性（第 14 条）
    std = c.standard_unit_price
    if std is None or not single:
        put("R-B4", "na", "標準単価のない品目です")
    elif total is None:
        put("R-B4", "missing", "総額が確定しないため判定できません")
    else:
        eff = total / order_qty
        ratio = eff / std
        if ratio > PRICE_TOLERANCE:
            put(
                "R-B4",
                "warn",
                f"実効単価 {eff:,.0f}円は標準単価 {std:,}円の {ratio:.0%}。申請書に理由が必要です",
            )
        else:
            put("R-B4", "pass", f"実効単価 {eff:,.0f}円（標準単価の {ratio:.0%}）")

    # R-B5 最小発注数量（第 15 条）
    if single and q.min_order_qty and q.min_order_qty > q.lines[0].quantity:
        surplus = order_qty - req.quantity
        ratio = surplus / req.quantity
        msg = f"最小ロット {q.min_order_qty:,}{req.unit}のため {surplus:,}{req.unit}（{ratio:.0%}）余ります。余剰分も総額に含めました"
        put("R-B5", "warn" if ratio > MOQ_SURPLUS_LIMIT else "pass", msg)
    else:
        put("R-B5", "pass", "依頼数量どおりに発注できます")

    # R-B7 有効期限（第 8 条 3 項）
    if q.valid_until is None:
        put("R-B7", "missing", "有効期限の記載がないため判定できません")
    elif q.valid_until < judge_date:
        put("R-B7", "fail", f"有効期限 {q.valid_until:%-m/%-d} を過ぎています。再見積が必要です")
    else:
        put("R-B7", "pass", f"有効期限 {q.valid_until:%-m/%-d}")

    # R-B9 金額の整合（第 8 条 4 項）
    if lines_sum != q.stated_subtotal:
        put(
            "R-B9",
            "warn",
            f"記載の小計 {_yen(q.stated_subtotal)} と明細の合計 {_yen(lines_sum)} が一致しません。明細の合計を採ります",
        )
    else:
        put("R-B9", "pass", "明細と小計が一致しています")

    # R-A5 予算（第 12 条）
    budget = req.budget_amount
    if total is not None:
        if total > budget:
            put(
                "R-A5",
                "fail",
                f"総調達コスト {_yen(total)} が予算 {_yen(budget)} を {_yen(total - budget)} 超えます",
            )
        else:
            put("R-A5", "pass", f"予算内（残り {_yen(budget - total)}）")
    elif known > budget:
        put("R-A5", "fail", f"分かっている金額だけで予算 {_yen(budget)} を超えます")
    else:
        put("R-A5", "missing", "総額が確定しないため判定できません")

    return QuoteEvaluation(
        quote_id=q.id,
        supplier=q.supplier,
        headline=q.stated_subtotal,
        order_quantity=order_qty,
        breakdown=breakdown,
        total=total,
        total_lower_bound=known,
        arrival=arrival,
        missing_fields=missing,
        findings={r: findings[r] for r in QUOTE_RULES},
    )


# ---- 案件全体 --------------------------------------------------------------


def quotes_needed(amount: int) -> int:
    """第 7 条：相見積の必要社数（10 万円未満 1 社、50 万円未満 2 社、それ以上 3 社）。"""
    return 1 if amount < 100_000 else 2 if amount < 500_000 else 3


@dataclass(frozen=True)
class Candidate:
    """見積依頼の候補（docs/m5_mail.md §3）。note があれば依頼はできるが注意が要る。"""

    supplier: SupplierFacts
    note: str | None


def rfq_candidates(category: str, suppliers: dict[str, SupplierFacts]) -> list[Candidate]:
    """第 6 条：取引中で品類を扱う会社だけ。第 10 条の基準未満には注記（依頼はできる）。
    評価の高い順・納期遵守率の高い順。"""
    out = []
    for s in suppliers.values():
        if s.status != "active" or category not in s.categories:
            continue
        note = (
            f"仕入先評価の基準未満（納期遵守率 {s.on_time_rate}%・評価 {s.rank}）。"
            "選ぶには調達部長の承認が要ります"
            if s.on_time_rate < ON_TIME_THRESHOLD or s.rank == "D"
            else None
        )
        out.append(Candidate(s, note))
    return sorted(
        out, key=lambda c: (c.note is not None, c.supplier.rank, -c.supplier.on_time_rate)
    )


def priority_of(req: PurchaseRequest) -> Priority:
    """購買依頼書の優先条件（第 13 条 1 項）。「納期」があれば納期優先、それ以外はコスト優先。"""
    return "delivery" if "納期" in req.priorities else "cost"


def _reason(
    best: QuoteEvaluation, cheapest: QuoteEvaluation | None, priority: Priority, c: CaseInput
) -> str:
    if cheapest is None or cheapest.quote_id == best.quote_id:
        if priority == "delivery":
            return "規程を満たす見積のうち、最も早く着き、総調達コストも最も低い"
        return "規程を満たす見積のうち、総調達コストが最も低い"
    name = c.suppliers[cheapest.supplier].name
    premium = (best.total or 0) - (cheapest.total or 0)
    if priority == "delivery" and best.arrival and cheapest.arrival:
        days = (cheapest.arrival - best.arrival).days
        return f"納期優先。総調達コスト最安の{name}より {_yen(premium)} 高いが、{days} 日早く着く"
    return f"総調達コスト最安の{name}より {_yen(premium)} 高いが、条件が同じなら納期と評価で優先"


_RANK_ORDER = {"A": 0, "B": 1, "C": 2, "D": 3}


def evaluate(c: CaseInput, judge_date: date) -> CaseEvaluation:
    req = c.request
    tiers = c.approval_tiers
    case_findings: dict[str, Finding] = {}

    # R-A1 対象範囲（第 2 条）
    unit_prices = [req.estimated_unit_price] + [
        q.lines[0].unit_price for q in c.quotes if len(q.lines) == 1 and not q.lines_are_set
    ]
    if max(unit_prices) >= SCOPE_UNIT_PRICE:
        case_findings["R-A1"] = Finding(
            "R-A1", "out_of_scope",
            f"1 点 {_yen(max(unit_prices))} は 30 万円以上のため、設備投資規程の対象です",
        )  # fmt: skip
        return CaseEvaluation(
            judge_date=judge_date, quotes={}, case_findings=case_findings,
            recommendation=Recommendation(None, None, hold=True, out_of_scope=True,
                                          reason="この規程の対象外です"),
            decision_amount=None, tier=None, aggregation=None, headline_cheapest=None,
        )  # fmt: skip
    case_findings["R-A1"] = Finding("R-A1", "pass", "間接材購買規程の対象です")

    evals = {q.id: _evaluate_quote(q, c, judge_date) for q in c.quotes}

    # R-C1 推薦（第 13 条）：優先条件で並べ、先頭を推薦する
    priority = priority_of(req)
    candidates = [e for e in evals.values() if e.eligible]

    def rank_key(e: QuoteEvaluation) -> tuple:  # type: ignore[type-arg]
        arrival = e.arrival or date.max
        cost = e.total if e.total is not None else e.total_lower_bound
        r = _RANK_ORDER[c.suppliers[e.supplier].rank]
        return (arrival, cost, r) if priority == "delivery" else (cost, arrival, r)

    best = min(candidates, key=rank_key, default=None)
    cheapest = min(candidates, key=lambda e: (e.total, e.arrival or date.max), default=None)

    def could_beat(e: QuoteEvaluation) -> bool:
        """不足情報だけで外れている見積が、照会の結果しだいで推薦を上回るか。"""
        if best is None:
            return True
        if priority == "delivery":
            return (
                e.arrival is None
                or e.arrival < (best.arrival or date.max)
                or (e.arrival == best.arrival and e.total_lower_bound < (best.total or 0))
            )
        return e.total_lower_bound < (best.total or 0)

    blockers = [e for e in evals.values() if e.blocked_only_by_missing and could_beat(e)]
    if not evals:
        rec = Recommendation(None, None, True, False, "見積がまだありません", priority)
    elif blockers:
        names = "、".join(c.suppliers[e.supplier].name for e in blockers)
        rec = Recommendation(
            None,
            None,
            True,
            False,
            f"{names}の不足情報しだいで順位が変わるため、照会の結果を待ちます",
            priority,
        )
    elif best is None:
        rec = Recommendation(None, None, True, False, "規程を満たす見積がありません", priority)
    else:
        reason = _reason(best, cheapest, priority, c)
        rec = Recommendation(
            best.quote_id, best.total, False, False, reason, priority,
            cheapest_quote_id=cheapest.quote_id if cheapest else None,
            premium=(best.total or 0) - (cheapest.total or 0) if cheapest else 0,
        )  # fmt: skip

    # 発注先：人が選んだ見積（選べるものに限る）、なければ推薦
    chosen = evals.get(c.selected) if c.selected else None
    if chosen is not None and not chosen.selectable:
        raise ValueError(f"{c.selected} は規程上、発注先に選べません")
    if chosen is None and rec.quote_id:
        chosen = evals[rec.quote_id]

    # 決裁の基準額：発注先があればその総額、保留なら分かっている最小額
    if chosen is not None and chosen.total is not None:
        amount: int | None = chosen.total
    elif rec.total is not None:
        amount = rec.total
    elif evals:
        amount = min(
            e.total if e.total is not None else e.total_lower_bound for e in evals.values()
        )
    else:
        amount = None

    # R-A2 相見積（第 7 条）
    if amount is not None:
        valid = sum(1 for q in c.quotes if q.valid_until and q.valid_until >= judge_date)
        need = quotes_needed(amount)
        if valid < need:
            case_findings["R-A2"] = Finding(
                "R-A2",
                "warn",
                f"{_yen(amount)} は {need} 社以上の見積が必要（有効な見積 {valid} 社）。特命理由を記載します",
            )
        else:
            case_findings["R-A2"] = Finding(
                "R-A2", "pass", f"{need} 社以上が必要で、{valid} 社から取得済み"
            )

    # R-A4 分割発注（第 16 条）と R-A3 決裁区分（第 18 条）
    tier = _tier_for(amount, tiers) if amount is not None else None
    aggregation = None
    if amount is not None:
        related = [
            r for r in c.related_cases
            if r.case_no != c.case_no and r.department == c.department and r.category == req.category
            and r.created_on <= judge_date and abs((c.created_on - r.created_on).days) <= SPLIT_WINDOW_DAYS
        ]  # fmt: skip
        combined = amount + sum(r.amount for r in related)
        combined_tier = _tier_for(combined, tiers)
        if related and combined_tier != tier:
            nos = [r.case_no for r in related]
            aggregation = (nos, combined)
            case_findings["R-A4"] = Finding(
                "R-A4", "warn",
                f"30 日以内の同一部門・同一品類の案件（{'、'.join(nos)}）と合算すると {_yen(combined)}。決裁区分を合算額で判定します",
            )  # fmt: skip
            tier = combined_tier
        elif related:
            case_findings["R-A4"] = Finding(
                "R-A4", "pass", "30 日以内の同種案件と合算しても決裁区分は変わりません"
            )
        else:
            case_findings["R-A4"] = Finding("R-A4", "pass", "合算の対象となる案件はありません")

    headline = min(evals.values(), key=lambda e: e.headline).quote_id if evals else None

    decision_tier = _tier_for(aggregation[1], tiers) if aggregation else tier
    reasons = _required_reasons(chosen, cheapest, case_findings, priority) if chosen else []
    route = [decision_tier] if decision_tier else []
    # 第 10 条：評価基準未満の取引先を選ぶなら、区分に関わらず調達部長の承認を加える
    b2 = chosen.findings.get("R-B2") if chosen else None
    if b2 and b2.result == "fail" and decision_tier and decision_tier < SUPPLY_HEAD_TIER:
        route.append(SUPPLY_HEAD_TIER)
    return CaseEvaluation(
        judge_date=judge_date,
        quotes=evals,
        case_findings=case_findings,
        recommendation=rec,
        decision_amount=aggregation[1] if aggregation else amount,
        tier=tier,
        aggregation=aggregation,
        headline_cheapest=headline,
        chosen=chosen.quote_id if chosen else None,
        required_reasons=reasons,
        approval_route=route,
    )


_PRIORITY_LABEL = {"cost": "コスト優先", "delivery": "納期優先"}


def _required_reasons(
    chosen: QuoteEvaluation,
    cheapest: QuoteEvaluation | None,
    case_findings: dict[str, Finding],
    priority: Priority,
) -> list[RequiredReason]:
    """選んだ見積で、申請書に書かなければならない理由（第 17 条四）。"""
    out: list[RequiredReason] = []
    a2 = case_findings.get("R-A2")
    if a2 and a2.result == "warn":
        out.append(RequiredReason("A7-2", "第7条2項", "相見積の社数が足りない理由（特命理由）"))
    f = chosen.findings
    if f.get("R-B2") and f["R-B2"].result == "fail":
        out.append(
            RequiredReason("A10", "第10条", "評価基準に届かない取引先を選ぶ理由（調達部長の承認）")
        )
    if f.get("R-B3") and f["R-B3"].result == "fail":
        out.append(
            RequiredReason(
                "A11", "第11条", "希望納期に間に合わない見積を選ぶ理由（依頼部門の了承）"
            )
        )
    if (
        cheapest is not None
        and cheapest.quote_id != chosen.quote_id
        and chosen.total is not None
        and cheapest.total is not None
        and chosen.total > cheapest.total
    ):
        out.append(
            RequiredReason("A13-3", "第13条3項", f"最安ではない理由（{_PRIORITY_LABEL[priority]}）")
        )
    if f.get("R-B4") and f["R-B4"].result == "warn":
        out.append(RequiredReason("A14", "第14条", "標準単価の 120% を超える理由"))
    return out
