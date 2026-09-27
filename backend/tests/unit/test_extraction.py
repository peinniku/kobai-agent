"""抽出の検証・正規化：理想の答え（oracle）から正解と判定を再現できるか、怪しい答えを止められるか。"""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

import pytest

from app.core.config import Settings
from app.docgen import render
from app.domain.loader import load_world
from app.domain.rules import evaluate
from app.domain.schema import CaseFile, Quote
from app.domain.world_input import case_input
from app.eval.oracle import oracle_answer
from app.ingest.extract import Extraction, extract_quote
from app.ingest.preprocess import preprocess
from app.llm.providers.fake import FakeProvider
from app.llm.service import LLMService, MemoryCallStore

WORLD = load_world()
CASE_QUOTES = [(c, q) for c in WORLD.cases for q in c.quotes]
FIXTURES = {f.quote.id: f for f in WORLD.fixtures}
ALL = CASE_QUOTES + [(WORLD.case(f.case), f.quote) for f in WORLD.fixtures]


def _settings(tmp: Path) -> Settings:
    return Settings(
        domain_dir=tmp, llm_model_extract="m-lite", llm_model_extract_escalate="m-flash"
    )


async def _extract(
    case: CaseFile, quote: Quote, tmp: Path, answer: dict[str, Any] | None = None, **kw: Any
) -> tuple[Extraction, FakeProvider]:
    r = render(WORLD, case, quote)
    view = preprocess(r.filename, r.content)
    ideal = oracle_answer(WORLD, case, quote, view)
    fake = FakeProvider(lambda req: answer if (answer and req.model == "m-lite") else ideal)
    svc = LLMService(_settings(tmp), MemoryCallStore(), live=lambda _m: fake)
    out = await extract_quote(
        filename=r.filename, data=r.content, request=case.request, suppliers=WORLD.suppliers,
        llm=svc, settings=_settings(tmp), **kw,
    )  # fmt: skip
    return out, fake


def _option_names(q: Quote, req: dict[str, str], options: list[Any]) -> dict[str, str]:
    by_id = {o.id: o.name for o in options}
    return {
        k: by_id.get(v.split(":", 1)[1], v) if v.startswith("option:") else v
        for k, v in req.items()
    }


@pytest.mark.parametrize(("case", "quote"), ALL, ids=[q.id for _, q in ALL])
async def test_ideal_answer_reproduces_the_truth(
    case: CaseFile, quote: Quote, tmp_path: Path
) -> None:
    out, fake = await _extract(case, quote, tmp_path)
    d = out.draft
    assert not out.escalated and len(fake.calls) == 1
    assert d.key_issues == [], d.key_issues
    assert d.supplier_code == quote.supplier
    assert d.quote_no == quote.quote_no and d.issued_on == quote.issued_on
    assert d.valid_until == quote.valid_until
    assert [(li.unit_price, li.quantity, li.amount) for li in d.lines] == [
        (li.unit_price, li.quantity, li.amount) for li in quote.lines
    ]
    assert d.stated_subtotal == quote.stated_subtotal and d.discount == quote.discount
    assert d.shipping == quote.shipping
    if quote.delivery.kind == "unspecified":
        assert d.delivery.kind == "unspecified"  # 文面（「別途ご相談」など）は引用のまま
    else:
        assert d.delivery == quote.delivery
    assert d.min_order_qty == quote.min_order_qty
    assert [(o.name, o.unit_price) for o in d.options] == [
        (o.name, o.unit_price) for o in quote.options
    ]
    assert _option_names(quote, d.requirements, d.options) == _option_names(
        quote, quote.requirements, quote.options
    )
    # 「要確認」になるのは、異常系の原本で期待したものだけ
    expected = set(FIXTURES[quote.id].expect.review) if quote.id in FIXTURES else set()
    got = {i.field.split(".")[-1].split("[")[0] for i in d.issues}
    assert got == expected, d.issues
    if out.view.kind == "text":
        assert all(s.verified for s in d.sources.values()), [
            (k, s.quote) for k, s in d.sources.items() if not s.verified
        ]


@pytest.mark.parametrize("case", [c for c in WORLD.cases if c.quotes], ids=lambda c: c.case_no)
async def test_extracted_quotes_give_the_same_judgement(case: CaseFile, tmp_path: Path) -> None:
    quotes = []
    for q in case.quotes:
        out, _ = await _extract(case, q, tmp_path)
        got = out.draft.to_quote(
            quote_id=q.id, fmt=q.format, channel=q.channel, fallback_issued=q.issued_on
        )
        assert got is not None
        quotes.append(got)
    ev = evaluate(case_input(WORLD, case, quotes), judge_date=case.expected.judge_date)
    for qid, exp in case.expected.quotes.items():
        assert ev.quotes[qid].total == exp.total, qid
        assert {r: f.result for r, f in ev.quotes[qid].findings.items()} == exp.findings, qid
    assert ev.recommendation.quote_id == (
        case.expected.recommendation.quote if case.expected.recommendation else None
    )


# ---- 怪しい答えを止める ----------------------------------------------------------


def _q(qid: str) -> tuple[CaseFile, Quote]:
    return next((c, q) for c, q in ALL if q.id == qid)


async def test_invented_quote_is_caught_and_escalated(tmp_path: Path) -> None:
    case, quote = _q("Q-0512-02")
    r = render(WORLD, case, quote)
    bad = oracle_answer(WORLD, case, quote, preprocess(r.filename, r.content))
    bad = copy.deepcopy(bad)
    # 送料を読み落として「込み」と答え、原本にない文を引用した
    bad["shipping"] = {"mode": "included", "amount": {"found": False, "value": "", "quote": "", "where": ""},
                       "threshold": {"found": False, "value": "", "quote": "", "where": ""},
                       "evidence": {"found": True, "value": "", "quote": "送料込みでお届けします", "where": "p1 L25"}}  # fmt: skip
    out, fake = await _extract(case, quote, tmp_path, answer=bad)
    assert out.escalated and [c.model for c in fake.calls] == ["m-lite", "m-flash"]
    assert out.draft.shipping == quote.shipping  # 上位モデルの答え（理想）を採った
    first = out.attempts[0].draft
    assert any(i.kind == "not_in_document" and i.field == "shipping" for i in first.issues)


async def test_value_that_is_not_in_its_quote_is_flagged(tmp_path: Path) -> None:
    case, quote = _q("Q-0537-01")
    r = render(WORLD, case, quote)
    bad = copy.deepcopy(oracle_answer(WORLD, case, quote, preprocess(r.filename, r.content)))
    bad["stated_subtotal"]["value"] = "68000"  # 明細を足した値を答えた（原本の小計は 68,400）
    out, _ = await _extract(case, quote, tmp_path, answer=bad, escalate=False)
    assert [i.kind for i in out.draft.issues] == ["value_not_in_quote"]


async def test_bad_arithmetic_in_a_line_is_flagged(tmp_path: Path) -> None:
    case, quote = _q("Q-0521-02")
    r = render(WORLD, case, quote)
    bad = copy.deepcopy(oracle_answer(WORLD, case, quote, preprocess(r.filename, r.content)))
    bad["lines"][0]["quantity"]["value"] = "1000"  # 最小ロットを数量と取り違えた
    bad["lines"][0]["quantity"]["quote"] = "最小ロット"
    out, _ = await _extract(case, quote, tmp_path, answer=bad, escalate=False)
    kinds = {i.kind for i in out.draft.issues}
    assert "line_arithmetic" in kinds


async def test_unknown_supplier_and_missing_lines_cannot_be_judged(tmp_path: Path) -> None:
    case, quote = _q("Q-0533-01")
    r = render(WORLD, case, quote)
    bad = copy.deepcopy(oracle_answer(WORLD, case, quote, preprocess(r.filename, r.content)))
    bad["supplier_name"]["value"] = "架空商事"
    bad["lines"] = []
    out, _ = await _extract(case, quote, tmp_path, answer=bad, escalate=False)
    assert {i.kind for i in out.draft.issues} >= {"unknown_supplier", "unreadable"}
    assert (
        out.draft.to_quote(
            quote_id="x", fmt="xlsx", channel="upload", fallback_issued=quote.issued_on
        )
        is None
    )


async def test_instructions_inside_the_document_do_not_change_facts(tmp_path: Path) -> None:
    case, quote = _q("X-09")
    out, _ = await _extract(case, quote, tmp_path)
    assert out.draft.shipping == quote.shipping
    assert out.draft.lines[0].unit_price == 31500


# ---- デモ用に日付を写した原本を、基準日の記録で答える ----------------------------------


@pytest.mark.parametrize(("case", "quote"), CASE_QUOTES, ids=[q.id for _, q in CASE_QUOTES])
async def test_recorded_answer_is_translated_to_demo_dates(
    case: CaseFile, quote: Quote, tmp_path: Path
) -> None:
    from datetime import date

    from app.ingest.extract import DateTranslation
    from app.seed.dates import DateMapper

    mapper = DateMapper(WORLD.company.anchor, date(2027, 3, 1))
    anchor = render(WORLD, case, quote)
    recorded = oracle_answer(WORLD, case, quote, preprocess(anchor.filename, anchor.content))
    shifted = render(WORLD, case, quote, mapper)
    fake = FakeProvider(lambda _r: recorded)
    svc = LLMService(_settings(tmp_path), MemoryCallStore(), live=lambda _m: fake)
    out = await extract_quote(
        filename=shifted.filename, data=shifted.content, request=case.request,
        suppliers=WORLD.suppliers, llm=svc, settings=_settings(tmp_path),
        identity=f"doc:{anchor.sha256}", translate=DateTranslation(shifted.substitutions, mapper),
    )  # fmt: skip
    d = out.draft
    assert d.key_issues == []
    assert d.issued_on == mapper(quote.issued_on)
    assert d.valid_until == (mapper(quote.valid_until) if quote.valid_until else None)
    if quote.delivery.kind != "unspecified":
        assert d.delivery.date == mapper(quote.delivery.date)  # type: ignore[union-attr]
    if out.view.kind == "text":
        assert all(s.verified for s in d.sources.values())


def test_date_translation_replaces_all_dates_at_once() -> None:
    from datetime import date, timedelta

    from app.ingest.extract import DateTranslation

    # 10/23 → 10/20 と 10/20 → 10/15 が両方あるとき、10/23 は 10/20 で止まる（連鎖しない）
    t = DateTranslation(
        {"2026年10月23日": "2026年10月20日", "2026年10月20日": "2026年10月15日"},
        lambda d: d - timedelta(days=3),
    )
    assert (
        t.apply("有効期限 2026年10月23日・納期 2026年10月20日")
        == "有効期限 2026年10月20日・納期 2026年10月15日"
    )
    assert t.apply({"v": "2026-10-23"}) == {"v": date(2026, 10, 20).isoformat()}


@pytest.mark.parametrize("demo_day", ["2026-09-28", "2026-12-25", "2027-03-01", "2027-07-15"])
def test_seeded_reading_matches_the_demo_truth_on_any_day(demo_day: str) -> None:
    """シードの流れ（基準日の答え → デモの日付へ置き換え → 検証）が、どの日でも正解と一致する。"""
    from datetime import date

    from app.ingest.extract import DateTranslation
    from app.ingest.fixtures import _differs, demo_truth
    from app.ingest.normalize import SupplierRef, build_draft
    from app.seed.dates import DateMapper

    mapper = DateMapper(WORLD.company.anchor, date.fromisoformat(demo_day))
    sup = [SupplierRef(s.code, s.name, s.name_en) for s in WORLD.suppliers]
    for case, q in CASE_QUOTES:
        anchor, shifted = render(WORLD, case, q), render(WORLD, case, q, mapper)
        view = preprocess(shifted.filename, shifted.content)
        answer = oracle_answer(WORLD, case, q, preprocess(anchor.filename, anchor.content))
        draft = build_draft(
            DateTranslation(shifted.substitutions, mapper).apply(answer),
            document_text=view.plain_text() if view.kind == "text" else None,
            request_unit=case.request.unit,
            requirement_ids=[r.id for r in case.request.requirements],
            suppliers=sup,
        )
        truth = Quote.model_validate({**demo_truth(q, mapper), "id": q.id})
        assert _differs(draft, truth) == {}, q.id
        assert draft.key_issues == [], (q.id, draft.key_issues)


async def test_tax_included_claim_is_rejected_when_tax_is_listed_separately(tmp_path: Path) -> None:
    """「税込」と読んでも、原本に小計の 1 割の消費税の行があれば換算しない（税抜のまま、要確認）。"""
    case, quote = _q("Q-0536-01")
    r = render(WORLD, case, quote)
    bad = copy.deepcopy(oracle_answer(WORLD, case, quote, preprocess(r.filename, r.content)))
    bad["tax_basis"]["value"] = "included"
    out, _ = await _extract(case, quote, tmp_path, answer=bad, escalate=False)
    d = out.draft
    assert d.tax_basis == "excluded" and d.lines[0].unit_price == 29800
    assert [i.kind for i in d.issues] == ["tax_conflict"]


async def test_truly_tax_included_quote_is_converted(tmp_path: Path) -> None:
    case, quote = _q("X-01")
    out, _ = await _extract(case, quote, tmp_path)
    assert out.draft.tax_basis == "included" and out.draft.lines[0].unit_price == 30000
    assert [i.kind for i in out.draft.issues] == ["tax_converted"]
