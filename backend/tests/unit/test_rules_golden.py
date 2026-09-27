"""基準案件の正解（domain/cases/*.yaml の expected）と判定エンジンの出力を突き合わせる。"""

from __future__ import annotations

from typing import Any

import pytest

from app.domain.loader import World, load_world
from app.domain.rules import CaseEvaluation, evaluate
from app.domain.schema import CaseFile, Quote
from app.domain.world_input import case_input

WORLD = load_world()


def _check(ev: CaseEvaluation, exp: Any, label: str) -> None:
    for qid, eq in exp.quotes.items():
        got = ev.quotes[qid]
        assert got.total == eq.total, (label, qid, "total")
        if eq.total_lower_bound is not None:
            assert got.total_lower_bound == eq.total_lower_bound, (label, qid)
        if eq.order_quantity is not None:
            assert got.order_quantity == eq.order_quantity, (label, qid)
        assert got.arrival == eq.arrival, (label, qid, "arrival")
        assert got.missing_fields == eq.missing_fields, (label, qid)
        results = {r: f.result for r, f in got.findings.items()}
        assert results == eq.findings, (
            label,
            qid,
            {r: (results[r], eq.findings[r]) for r in results if results[r] != eq.findings[r]},
        )
    assert {r: f.result for r, f in ev.case_findings.items()} == exp.case_findings, label
    rec = exp.recommendation
    assert ev.recommendation.hold == rec.hold, label
    assert ev.recommendation.out_of_scope == rec.out_of_scope, label
    assert ev.recommendation.quote_id == rec.quote, label
    assert ev.recommendation.total == rec.total, label
    assert ev.tier == exp.tier, label
    if exp.headline_cheapest:
        assert ev.headline_cheapest == exp.headline_cheapest, label


@pytest.mark.parametrize("case", WORLD.cases, ids=lambda c: c.case_no)
def test_golden(case: CaseFile) -> None:
    ev = evaluate(case_input(WORLD, case), case.expected.judge_date)
    _check(ev, case.expected, case.case_no)


def test_aggregation_detail() -> None:
    case = WORLD.case("REQ-2026-0536")
    ev = evaluate(case_input(WORLD, case), case.expected.judge_date)
    assert ev.aggregation == (["REQ-2026-0533"], 655_600)
    assert ev.decision_amount == 655_600


def _patched(world: World, case: CaseFile, replies: dict[str, Any]) -> list[Quote]:
    out = []
    for q in case.quotes:
        patch = replies.get(q.id, {}).get("patch")
        out.append(Quote.model_validate({**q.model_dump(), **patch}) if patch else q)
    return out


@pytest.mark.parametrize("scenario", ["default", "shipping_flips", "late_delivery"])
def test_inquiry_scenarios(scenario: str) -> None:
    """照会の回答で不足情報が埋まると、推薦がシナリオどおりに決まる。"""
    case = WORLD.case("REQ-2026-0525")
    sc = case.model_extra["inquiry_scenarios"][scenario]  # type: ignore[index]
    ev = evaluate(
        case_input(WORLD, case, _patched(WORLD, case, sc["replies"])), case.expected.judge_date
    )
    exp = sc["expected"]
    assert {k: v.total for k, v in ev.quotes.items()} == exp["totals"]
    assert ev.recommendation.quote_id == exp["recommendation"]["quote"]
    assert ev.recommendation.total == exp["recommendation"]["total"]
    assert ev.tier == exp["tier"]
    for qid, rules in exp.get("failing", {}).items():
        for r in rules:
            assert ev.quotes[qid].findings[r].result == "fail"


def test_deterministic() -> None:
    case = WORLD.case("REQ-2026-0512")
    a = evaluate(case_input(WORLD, case), case.expected.judge_date)
    b = evaluate(case_input(WORLD, case), case.expected.judge_date)
    assert a == b


def test_delivery_priority_explains_premium() -> None:
    """納期優先の 0512：最安の GTS ではなく 4 日早いアオバを推薦し、差額と理由を返す。"""
    case = WORLD.case("REQ-2026-0512")
    ev = evaluate(case_input(WORLD, case), case.expected.judge_date)
    r = ev.recommendation
    assert r.priority == "delivery"
    assert r.quote_id == "Q-0512-01"
    assert r.cheapest_quote_id == "Q-0512-03"
    assert r.premium == 90_000
    assert "4 日早く着く" in r.reason


def test_cost_priority_when_not_specified() -> None:
    case = WORLD.case("REQ-2026-0512")
    req = case.request.model_copy(update={"priorities": []})
    ev = evaluate(
        case_input(WORLD, case.model_copy(update={"request": req})), case.expected.judge_date
    )
    assert ev.recommendation.priority == "cost"
    assert ev.recommendation.quote_id == "Q-0512-03"
    assert ev.recommendation.premium == 0


def test_delivery_priority_holds_when_unknown_arrival_could_win() -> None:
    """納期優先で、納期未記載の見積があれば（もっと早いかもしれないので）保留する。"""
    case = WORLD.case("REQ-2026-0525")
    req = case.request.model_copy(update={"priorities": ["納期"]})
    sc = case.model_extra["inquiry_scenarios"]["default"]  # type: ignore[index]
    # ユニの送料だけ判明、セーフティの納期は未記載のまま
    quotes = _patched(WORLD, case, {"Q-0525-02": sc["replies"]["Q-0525-02"]})
    ev = evaluate(
        case_input(WORLD, case.model_copy(update={"request": req}), quotes),
        case.expected.judge_date,
    )
    assert ev.recommendation.hold
    assert "セーフティワークス" in ev.recommendation.reason
