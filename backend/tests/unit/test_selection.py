"""発注先の選定・任意オプション・申請書に必要な理由・決裁ルート（M4）。"""

from __future__ import annotations

from dataclasses import replace

import pytest

from app.domain.loader import load_world
from app.domain.rules import evaluate
from app.domain.world_input import case_input

WORLD = load_world()


def _ev(case_no: str, **kw: object):
    c = WORLD.case(case_no)
    ci = replace(case_input(WORLD, c), **kw)  # type: ignore[arg-type]
    return evaluate(ci, judge_date=c.expected.judge_date)


def test_default_choice_is_the_recommendation_with_its_reasons() -> None:
    ev = _ev("REQ-2026-0512")
    assert ev.chosen == "Q-0512-01"
    assert [r.code for r in ev.required_reasons] == ["A13-3"]  # 納期優先で最安ではない
    assert ev.approval_route == ["T2"]


def test_choosing_the_cheapest_needs_no_price_reason() -> None:
    ev = _ev("REQ-2026-0512", selected="Q-0512-03")
    assert ev.chosen == "Q-0512-03" and ev.required_reasons == []
    assert ev.decision_amount == 2_130_000


def test_choosing_a_supplier_below_the_rating_threshold() -> None:
    ev = _ev("REQ-2026-0536", selected="Q-0536-02")  # ミナト電機（遵守率 82%）
    assert ev.quotes["Q-0536-02"].selectable
    assert [r.code for r in ev.required_reasons] == ["A10"]
    assert ev.approval_route == ["T2"]  # 0533 との合算で、すでに調達部長の区分
    # 合算がなければ課長の区分。それでも第 10 条で調達部長の承認を加える（2 段）
    alone = _ev("REQ-2026-0536", selected="Q-0536-02", related_cases=[])
    assert alone.approval_route == ["T1", "T2"]


def test_quotes_that_break_hard_rules_cannot_be_chosen() -> None:
    ev = _ev("REQ-2026-0512")
    assert not ev.quotes["Q-0512-02"].selectable  # 予算超過（第 12 条）
    with pytest.raises(ValueError, match="選べません"):
        _ev("REQ-2026-0512", selected="Q-0512-02")


def test_optional_option_is_added_only_when_chosen() -> None:
    base = _ev("REQ-2026-0512").quotes["Q-0512-02"].total
    ev = _ev("REQ-2026-0512", optional={"Q-0512-02": frozenset({"kitting"})})
    q = ev.quotes["Q-0512-02"]
    assert q.total == (base or 0) + 75_000
    assert any(i.label.endswith("（任意）") for i in q.breakdown)
    # 必須条件のためのオプションは二重に足さない
    again = _ev("REQ-2026-0512", optional={"Q-0512-02": frozenset({"ext-warranty"})})
    assert again.quotes["Q-0512-02"].total == base
