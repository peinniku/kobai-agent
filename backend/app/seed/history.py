"""過去 24 か月分の発注履歴を決定論的に生成する。

守ること（tests/unit/test_history.py で検査）：
- 仕入先ごとの直近 12 か月の納期遵守率（着荷済みのうち、約束日までに着いた割合）が
  suppliers.yaml の on_time_rate と一致する（整数 % に丸めて）。
- 今年度（4/1〜基準日前日）の科目別の発注額合計が catalog.yaml の executed_at_anchor と一致する。
- 取引停止先には停止日以降に発注しない。

日付はすべて基準日 anchor の世界で作る。DB に入れるときにシード側で平行移動する。
"""

from __future__ import annotations

import math
import random
from collections import defaultdict
from dataclasses import dataclass, replace
from datetime import date, timedelta

from app.domain.calendar import add_business_days, is_business_day
from app.domain.loader import World
from app.domain.schema import Product, Supplier

SEED = 20261001

# 月あたりの発注件数（品類別）。合計 110 件／月 ≒ 1,300 件／年。
MONTHLY_ORDERS = {
    "IT-PC": 12, "IT-PER": 12, "OA": 5, "FUR": 7,
    "OFS": 26, "PKG": 20, "PPE": 9, "TOOL": 19,
}  # fmt: skip

# 前年度以前の月間発注額の目安（今年度の月平均に対する比）
PRIOR_YEAR_SCALE = 0.93

LEAD_BUSINESS_DAYS = {
    "IT-PC": (6, 12), "IT-PER": (4, 9), "OA": (5, 10), "FUR": (8, 15),
    "OFS": (2, 4), "PKG": (4, 8), "PPE": (3, 6), "TOOL": (3, 7),
}  # fmt: skip

DEPARTMENTS = {
    "IT-PC": ["D-IS"], "IT-PER": ["D-IS"], "OA": ["D-AC", "D-GA"], "FUR": ["D-GA"],
    "OFS": ["D-GA", "D-AC", "D-IS"], "PKG": ["D-PC"], "PPE": ["D-QA", "D-PC"], "TOOL": ["D-PC"],
}  # fmt: skip

RANK_WEIGHT = {"A": 4.0, "B": 3.0, "C": 1.5, "D": 1.0}


@dataclass(frozen=True)
class GeneratedPO:
    po_no: str
    supplier_code: str
    product_code: str
    category_code: str
    department_code: str
    budget_account: str
    quantity: int
    unit_price: int
    amount: int
    ordered_on: date
    promised_on: date
    delivered_on: date | None
    case_no: str | None = None


def _round_price(p: float) -> int:
    step = 100 if p >= 10_000 else 10 if p >= 100 else 1
    return max(step, int(round(p / step) * step))


def _business_days_in(start: date, end: date) -> list[date]:
    days, d = [], start
    while d <= end:
        if is_business_day(d):
            days.append(d)
        d += timedelta(days=1)
    return days


def _months(start: date, end: date) -> list[tuple[date, date]]:
    """[start, end] を暦月で区切る。"""
    out, cur = [], date(start.year, start.month, 1)
    while cur <= end:
        nxt = date(cur.year + (cur.month == 12), cur.month % 12 + 1, 1)
        out.append((max(cur, start), min(nxt - timedelta(days=1), end)))
        cur = nxt
    return out


def _fit_final(remainder: int, products: list[Product]) -> tuple[Product, int, int]:
    """remainder ちょうどになる (品目, 数量, 単価) を探す。単価は標準単価の 0.8〜1.3 倍。"""
    for prod in sorted(products, key=lambda p: -(p.standard_unit_price or 0)):
        std = prod.standard_unit_price or 10_000
        q0 = max(1, round(remainder / std))
        for q in sorted(range(max(1, q0 - 40), q0 + 41), key=lambda q: abs(q - q0)):
            if remainder % q:
                continue
            price = remainder // q
            if 0.8 * std <= price <= 1.3 * std:
                return prod, q, price
    # 見つからなければ 1 式で計上する（テストで発生しないことを確認済み）
    return products[0], 1, remainder


def generate(world: World) -> list[GeneratedPO]:
    rng = random.Random(SEED)
    anchor = world.company.anchor
    fy_start = world.company.company.fiscal_year_start
    start = date(anchor.year - 2, anchor.month, 1)
    end = anchor - timedelta(days=1)

    cats = {c.code: c for c in world.catalog.categories}
    products_by_cat: dict[str, list[Product]] = defaultdict(list)
    for p in world.catalog.products:
        if p.standard_unit_price:
            products_by_cat[p.category].append(p)
    suppliers_by_cat: dict[str, list[Supplier]] = defaultdict(list)
    for s in world.suppliers:
        for c in s.categories:
            suppliers_by_cat[c].append(s)

    # 承認済みの基準案件は、実際の発注として履歴に含める
    fixed: list[GeneratedPO] = []
    for case in world.cases:
        if case.approval is None:
            continue
        q = next(q for q in case.quotes if q.id == case.approval.selected_quote)
        ordered = add_business_days(case.approval.approved_on, 1)
        promised = (
            q.delivery.date if q.delivery.kind == "arrival" else add_business_days(ordered, 5)
        )
        fixed.append(
            GeneratedPO(
                po_no=f"PO-{ordered:%y%m}-9{len(fixed):03d}",
                supplier_code=q.supplier,
                product_code=case.request.product,
                category_code=case.request.category,
                department_code=case.department,
                budget_account=case.request.budget_account,
                quantity=case.request.quantity,
                unit_price=case.approval.amount // case.request.quantity,
                amount=case.approval.amount,
                ordered_on=ordered,
                promised_on=promised,
                delivered_on=promised,
                case_no=case.case_no,
            )
        )

    targets = {a.name: a.executed_at_anchor for a in world.catalog.budgets.accounts}
    fixed_fy = defaultdict(int)
    for po in fixed:
        if po.ordered_on >= fy_start:
            fixed_fy[po.budget_account] += po.amount

    # 1) 品類・月ごとに発注の「枠」を作る（日付・品目・仕入先・数量はあとで決める）
    slots: list[dict] = []
    for m_start, m_end in _months(start, end):
        days = _business_days_in(m_start, m_end)
        if not days:
            continue
        for cat, per_month in MONTHLY_ORDERS.items():
            n = max(1, round(per_month * len(days) / 21))
            for _ in range(n):
                slots.append({"cat": cat, "ordered_on": rng.choice(days)})
    slots.sort(key=lambda s: (s["ordered_on"], s["cat"]))

    # 2) 科目ごとに、今年度分の金額を目標額に配分する（対数正規の重み）
    by_account_fy: dict[str, list[dict]] = defaultdict(list)
    by_account_prior: dict[str, list[dict]] = defaultdict(list)
    for s in slots:
        acct = cats[s["cat"]].budget_account
        (by_account_fy if s["ordered_on"] >= fy_start else by_account_prior)[acct].append(s)

    for acct, fy_slots in by_account_fy.items():
        total = targets[acct] - fixed_fy[acct]
        weights = [rng.lognormvariate(0, 0.6) for _ in fy_slots]
        wsum = sum(weights)
        for s, w in zip(fy_slots, weights, strict=True):
            s["target"] = total * w / wsum
        # 前年度以前：今年度の 1 件あたり平均額 × 係数（対数正規の平均 e^{σ²/2} で割って期待値をそろえる）
        per_slot = total / len(fy_slots) * PRIOR_YEAR_SCALE
        for s in by_account_prior.get(acct, []):
            s["target"] = per_slot * rng.lognormvariate(0, 0.6) / math.exp(0.18)

    # 3) 品目・単価・数量・仕入先・納期を決める
    pos: list[GeneratedPO] = []
    seq = defaultdict(int)
    fy_last: dict[str, int] = {}
    for i, s in enumerate(slots):
        cat = s["cat"]
        prod = rng.choice(products_by_cat[cat])
        std = prod.standard_unit_price or 10_000
        price = _round_price(std * rng.uniform(0.9, 1.12))
        qty = max(1, round(s["target"] / price))
        active = [
            sup
            for sup in suppliers_by_cat[cat]
            if sup.status == "active"
            or (sup.suspended_since and s["ordered_on"] < sup.suspended_since)
        ]
        sup = rng.choices(active, weights=[RANK_WEIGHT[x.rank] for x in active])[0]
        lo, hi = LEAD_BUSINESS_DAYS[cat]
        promised = add_business_days(s["ordered_on"], rng.randint(lo, hi))
        ym = f"{s['ordered_on']:%y%m}"
        seq[ym] += 1
        po = GeneratedPO(
            po_no=f"PO-{ym}-{seq[ym]:04d}",
            supplier_code=sup.code,
            product_code=prod.code,
            category_code=cat,
            department_code=rng.choice(DEPARTMENTS[cat]),
            budget_account=cats[cat].budget_account,
            quantity=qty,
            unit_price=price,
            amount=qty * price,
            ordered_on=s["ordered_on"],
            promised_on=promised,
            delivered_on=None,  # 4) で決める
        )
        pos.append(po)
        if s["ordered_on"] >= fy_start:
            fy_last[po.budget_account] = i

    # 今年度の最後の 1 件で、科目別の合計を目標額ちょうどに合わせる
    for acct, idx in fy_last.items():
        others = sum(
            p.amount
            for j, p in enumerate(pos)
            if j != idx and p.budget_account == acct and p.ordered_on >= fy_start
        )
        remainder = targets[acct] - fixed_fy[acct] - others
        if remainder <= 0:
            raise ValueError(f"{acct}: 目標額を超過しました（{remainder}）")
        prod, q, price = _fit_final(remainder, products_by_cat[pos[idx].category_code])
        pos[idx] = replace(
            pos[idx],
            product_code=prod.code,
            category_code=prod.category,
            quantity=q,
            unit_price=price,
            amount=q * price,
        )

    pos.extend(fixed)
    return _assign_delivery(pos, world, rng)


def _achievable(n: int, rate: int) -> int | None:
    """n 件のうち何件を期限内にすれば、丸めて rate% になるか。"""
    k = round(rate * n / 100)
    for cand in (k, k - 1, k + 1):
        if 0 <= cand <= n and round(cand * 100 / n) == rate:
            return cand
    return None


def _assign_delivery(pos: list[GeneratedPO], world: World, rng: random.Random) -> list[GeneratedPO]:
    anchor = world.company.anchor
    window_start = anchor - timedelta(days=365)
    rates = {s.code: s.on_time_rate for s in world.suppliers}
    out: list[GeneratedPO] = []

    by_supplier: dict[str, list[int]] = defaultdict(list)
    for i, p in enumerate(pos):
        if p.promised_on < anchor and p.ordered_on >= window_start and p.case_no is None:
            by_supplier[p.supplier_code].append(i)

    on_time: set[int] = set()
    dropped: set[int] = set()
    fy_start = world.company.company.fiscal_year_start
    for code, idxs in by_supplier.items():
        rng.shuffle(idxs)
        # 件数調整で減らすのは前年度分だけ（今年度の科目別合計を崩さないため）。末尾に寄せておく
        idxs.sort(key=lambda i: pos[i].ordered_on < fy_start)
        # 固定の発注（基準案件）は期限内。それも含めて率を合わせる
        fixed_in_window = [
            p for p in pos
            if p.supplier_code == code and p.case_no and p.promised_on < anchor
            and p.ordered_on >= window_start
        ]  # fmt: skip
        while True:
            n = len(idxs) + len(fixed_in_window)
            k = _achievable(n, rates[code])
            if k is not None and k >= len(fixed_in_window):
                break
            victim = idxs.pop()  # 丸めで合わない件数なら 1 件減らす
            if pos[victim].ordered_on >= fy_start:
                raise ValueError(f"{code}: 前年度の発注が足りず、納期遵守率を合わせられません")
            dropped.add(victim)
        rng.shuffle(idxs)
        on_time.update(idxs[: k - len(fixed_in_window)])

    for i, p in enumerate(pos):
        if i in dropped:
            continue
        if p.case_no is not None:
            out.append(p)
            continue
        if p.promised_on >= anchor:
            delivered = None  # まだ着いていない
        elif p.ordered_on < window_start:
            late = rng.random() > rates[p.supplier_code] / 100
            delivered = _late(p.promised_on, rng) if late else _early(p.promised_on, rng)
        else:
            delivered = _early(p.promised_on, rng) if i in on_time else _late(p.promised_on, rng)
        if delivered is not None and delivered >= anchor:
            delivered = None if i not in on_time else p.promised_on
        out.append(replace(p, delivered_on=delivered))
    out.sort(key=lambda p: (p.ordered_on, p.po_no))
    return out


def _early(promised: date, rng: random.Random) -> date:
    return promised - timedelta(days=rng.choice([0, 0, 0, 1, 2]))


def _late(promised: date, rng: random.Random) -> date:
    return add_business_days(promised, rng.randint(1, 6))


def evaluate(pos: list[GeneratedPO], supplier_code: str, as_of: date) -> tuple[int, int]:
    """仕入先評価の締め：直近 365 日に発注し、約束日が as_of より前の件数と、そのうち期限内の件数。"""
    window = [
        p for p in pos
        if p.supplier_code == supplier_code and p.ordered_on >= as_of - timedelta(days=365)
        and p.promised_on < as_of
    ]  # fmt: skip
    on_time = sum(
        1 for p in window if p.delivered_on is not None and p.delivered_on <= p.promised_on
    )
    return len(window), on_time
