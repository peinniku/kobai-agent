"""domain/ の YAML が互いに矛盾していないことを確かめる。

ここで守っているのは「設定そのものの正しさ」。判定エンジンの正しさは M2 のゴールデンテストで確かめる。
"""

from __future__ import annotations

import itertools

import pytest

from app.domain.calendar import add_business_days, is_business_day
from app.domain.loader import World, load_world


@pytest.fixture(scope="module")
def world() -> World:
    return load_world()


def test_references_resolve(world: World) -> None:
    dept = {d.code for d in world.company.departments}
    logins = {u.login for u in world.company.users}
    cats = {c.code for c in world.catalog.categories}
    prods = {p.code: p for p in world.catalog.products}
    accounts = {a.name for a in world.catalog.budgets.accounts}
    suppliers = {s.code: s for s in world.suppliers}

    for u in world.company.users:
        assert u.department in dept
        assert (u.role == "approver") == (u.tier is not None), u.login
    for c in world.catalog.categories:
        assert c.budget_account in accounts
    for p in world.catalog.products:
        assert p.category in cats
    for s in world.suppliers:
        assert set(s.categories) <= cats, s.code
        assert s.contact.email.endswith(".example.jp")
    for case in world.cases:
        assert case.department in dept
        assert case.requester in logins and case.buyer in logins
        assert case.request.product in prods
        assert prods[case.request.product].category == case.request.category
        assert case.request.budget_account in accounts
        req_ids = {r.id for r in case.request.requirements}
        for q in case.quotes:
            assert q.supplier in suppliers
            assert set(q.requirements) == req_ids, q.id
            option_ids = {o.id for o in q.options}
            for v in q.requirements.values():
                if v.startswith("option:"):
                    assert v.removeprefix("option:") in option_ids, (q.id, v)
                else:
                    assert v in {"base", "unsatisfiable", "unknown"}, (q.id, v)
        assert set(case.expected.quotes) == {q.id for q in case.quotes}


def test_approval_tiers_are_contiguous(world: World) -> None:
    tiers = world.company.approval_tiers
    assert tiers[0].min == 0
    for a, b in itertools.pairwise(tiers):
        assert a.max == b.min
    assert tiers[-1].max is None
    approvers = {u.tier for u in world.company.users if u.role == "approver"}
    assert approvers == {t.tier for t in tiers}


def test_budget_totals_match_docs(world: World) -> None:
    accounts = world.catalog.budgets.accounts
    assert sum(a.annual for a in accounts) == 1_000_000_000
    assert sum(a.executed_at_anchor for a in accounts) == 543_300_000


def test_as_is_numbers(world: World) -> None:
    asis = world.company.as_is
    assert sum(asis.minutes_per_case.values()) == 80
    r = asis.returns_last_year
    assert sum(r.by_phase.values()) == 132
    assert round(132 / r.total_applications * 100, 1) == 10.0
    assert round((r.by_phase["C"] + r.by_phase["D"]) / 132 * 100, 1) == 81.1


def test_quote_line_amounts(world: World) -> None:
    """明細の金額は単価×数量。小計の誤記は意図したもの（0537）だけ。"""
    intentional_typos = {"Q-0537-01"}
    for case in world.cases:
        for q in case.quotes:
            for line in q.lines:
                assert line.amount == line.unit_price * line.quantity, (q.id, line)
            computed = sum(line.amount for line in q.lines)
            if q.id in intentional_typos:
                assert computed != q.stated_subtotal
            else:
                assert computed == q.stated_subtotal, q.id


def test_dates_are_business_days(world: World) -> None:
    for case in world.cases:
        assert is_business_day(case.created_on), case.case_no
        for q in case.quotes:
            assert is_business_day(q.issued_on), q.id
            # 有効期限も営業日にそろえる（デモ日への写像で前後関係を保つため。app/seed/dates.py）
            assert q.valid_until is not None, q.id  # 基準案件はすべて有効期限を書く
            assert is_business_day(q.valid_until), q.id


def test_business_day_arithmetic() -> None:
    from datetime import date

    # 10/14（水）出荷 → 2 営業日後は 10/16（金）
    assert add_business_days(date(2026, 10, 14), 2) == date(2026, 10, 16)
    # 10/9（金）＋1 営業日：10/12 はスポーツの日 → 10/13（火）
    assert add_business_days(date(2026, 10, 9), 1) == date(2026, 10, 13)
