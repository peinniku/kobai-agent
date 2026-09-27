"""発注履歴の生成器が、マスタの数字（納期遵守率・科目別の執行額）を再現すること。"""

from __future__ import annotations

from collections import defaultdict

import pytest

from app.domain.loader import World, load_world
from app.seed.history import GeneratedPO, evaluate, generate


@pytest.fixture(scope="module")
def world() -> World:
    return load_world()


@pytest.fixture(scope="module")
def pos(world: World) -> list[GeneratedPO]:
    return generate(world)


def test_deterministic(world: World, pos: list[GeneratedPO]) -> None:
    assert generate(world) == pos


def test_volume(world: World, pos: list[GeneratedPO]) -> None:
    per_year = len(pos) / 2
    assert 1_200 <= per_year <= 1_400


def test_on_time_rates_match_master(world: World, pos: list[GeneratedPO]) -> None:
    for s in world.suppliers:
        n, ok = evaluate(pos, s.code, world.company.anchor)
        assert n >= 20, s.code
        assert round(ok * 100 / n) == s.on_time_rate, s.code


def test_fiscal_year_spend_matches_budget(world: World, pos: list[GeneratedPO]) -> None:
    fy = world.company.company.fiscal_year_start
    spent: dict[str, int] = defaultdict(int)
    for p in pos:
        if p.ordered_on >= fy:
            spent[p.budget_account] += p.amount
    for a in world.catalog.budgets.accounts:
        assert spent[a.name] == a.executed_at_anchor, a.name


def test_invariants(world: World, pos: list[GeneratedPO]) -> None:
    anchor = world.company.anchor
    suppliers = {s.code: s for s in world.suppliers}
    products = {p.code: p for p in world.catalog.products}
    assert len({p.po_no for p in pos}) == len(pos)
    for p in pos:
        assert p.amount == p.quantity * p.unit_price
        assert p.ordered_on < anchor
        assert p.category_code in suppliers[p.supplier_code].categories
        assert products[p.product_code].category == p.category_code
        s = suppliers[p.supplier_code]
        if s.suspended_since:
            assert p.ordered_on < s.suspended_since
        if p.delivered_on is not None:
            assert p.delivered_on < anchor


def test_prices_are_plausible(world: World, pos: list[GeneratedPO]) -> None:
    std = {p.code: p.standard_unit_price for p in world.catalog.products}
    for p in pos:
        base = std[p.product_code]
        if base:
            assert 0.8 * base <= p.unit_price <= 1.3 * base, p
