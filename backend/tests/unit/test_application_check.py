"""申請書の事実の一覧・定型文・検証（R-D1）。"""

from __future__ import annotations

from dataclasses import replace

from app.application.facts import build_facts
from app.application.template import template_draft
from app.application.verify import ApplicationBody, check
from app.domain.loader import load_world
from app.domain.rules import evaluate
from app.domain.world_input import case_input

WORLD = load_world()
NAMES = [s.name for s in WORLD.suppliers]


def _setup(case_no: str, **kw: object):
    c = WORLD.case(case_no)
    ci = replace(case_input(WORLD, c), **kw)  # type: ignore[arg-type]
    ev = evaluate(ci, judge_date=c.expected.judge_date)
    return build_facts(ci, ev), ev.required_reasons


def _kinds(body: ApplicationBody, case_no: str = "REQ-2026-0512") -> list[tuple[str, str]]:
    sheet, req = _setup(case_no)
    return [(i.severity, i.kind) for i in check(body, sheet, req, NAMES).issues]


def test_template_draft_passes_when_no_human_judgement_is_needed() -> None:
    for no in ["REQ-2026-0512", "REQ-2026-0518", "REQ-2026-0536", "REQ-2026-0537"]:
        sheet, req = _setup(no)
        r = check(template_draft(sheet, req), sheet, req, NAMES)
        assert r.ok, (no, r.issues)


def test_template_leaves_a_blank_for_reasons_only_a_person_can_give() -> None:
    sheet, req = _setup("REQ-2026-0521")  # 第 14 条（標準単価の 120% 超）
    body = template_draft(sheet, req)
    r = check(body, sheet, req, NAMES)
    assert not r.ok and "【理由を書いてください】" in body.special_reasons["A14"]


def _good() -> ApplicationBody:
    sheet, req = _setup("REQ-2026-0512")
    return template_draft(sheet, req)


def test_a_number_not_in_the_facts_blocks_submission_and_hints_the_right_one() -> None:
    body = _good()
    body.non_selection["Q-0512-02"] = body.non_selection["Q-0512-02"].replace(
        "を 40,000円", "を 45,000円"
    )
    sheet, req = _setup("REQ-2026-0512")
    r = check(body, sheet, req, NAMES)
    bad = [i for i in r.issues if i.kind == "number"]
    assert not r.ok and [i.span for i in bad] == ["45,000"] and "40,000円" in (bad[0].hint or "")


def test_man_yen_notation_and_article_numbers_are_understood() -> None:
    body = _good()
    body.selection_reason += "総調達コストは 222万円 である[[F5]]。第13条3項に基づく。"
    assert all(s != "block" for s, _ in _kinds(body))


def test_wrong_date_unknown_citation_and_foreign_supplier_are_blocked() -> None:
    body = _good()
    body.selection_reason += "着荷は 10/18 である[[F6]]。"
    assert ("block", "date") in _kinds(body)
    body = _good()
    body.selection_reason += "評価は A である[[F99]]。"
    assert ("block", "citation") in _kinds(body)
    body = _good()
    body.selection_reason += "ミナト電機商事より有利である。"
    assert ("block", "name") in _kinds(body)


def test_missing_sections_and_reasons_are_blocked() -> None:
    body = _good()
    del body.non_selection["Q-0512-03"]
    assert ("block", "section") in _kinds(body)
    body = _good()
    body.special_reasons["A13-3"] = "納期を優先した[[F1]]。"  # 最安との差額（F9）を引用していない
    assert ("block", "reason") in _kinds(body)
    body = _good()
    body.special_reasons = {}
    assert ("block", "reason") in _kinds(body)


def test_choosing_another_quote_changes_the_facts_and_reasons() -> None:
    sheet, req = _setup("REQ-2026-0536", selected="Q-0536-02")
    assert [r.code for r in req] == ["A10"]
    assert sheet.by_key("chosen.R-B2") is not None  # 評価基準未満の事実が「選定先」のものになる
    assert "Q-0536-01" in {f.quote_id for f in sheet.facts}


def test_claiming_an_approval_that_has_not_happened_blocks_submission() -> None:
    body = _good()
    body.special_reasons["A13-3"] += "調達部長の承認を得ているため選定する。"
    assert ("block", "claim") in _kinds(body)
    body = _good()
    body.special_reasons["A13-3"] += "調達部長の承認が必要である。"  # 必要と書くのはよい
    assert ("block", "claim") not in _kinds(body)


def test_only_a_delivery_first_reason_for_not_taking_the_cheapest_is_factual() -> None:
    sheet, _ = _setup("REQ-2026-0512")  # 納期優先で、選定先が最安より早く着く
    assert sheet.factual_reasons == {"A13-3"}
    sheet, _ = _setup("REQ-2026-0521")  # 第 14 条は担当者の判断
    assert sheet.factual_reasons == set()


def test_text_that_is_not_japanese_blocks_submission() -> None:
    """担当者が中国語で補足しても、本文にそのまま入れば止める（受け入れで実際に起きた）。"""
    body = _good()
    body.special_reasons["A13-3"] += "我们之前在这家公司多次采购。"
    sheet, req = _setup("REQ-2026-0512")
    spans = [i.span for i in check(body, sheet, req, NAMES).issues if i.kind == "language"]
    assert spans == ["我们之前在这家公司多次采购"]
    body = _good()
    body.selection_reason += "Windows 11 Pro を満たす[[F3]]。"  # 製品名の英字はよい
    assert ("block", "language") not in _kinds(body)


def test_the_argument_explains_what_looks_cheap_and_what_was_given_up() -> None:
    from app.application.argument import build_argument

    c = WORLD.case("REQ-2026-0512")
    ci = case_input(WORLD, c)
    ev = evaluate(ci, judge_date=c.expected.judge_date)
    memo = "\n".join(build_argument(ev, build_facts(ci, ev), ev.required_reasons))
    assert "結論：アオバ情報システム" in memo and "依頼の補足" in memo
    assert "代償：グローバルテックサプライ" in memo and "見かけの価格：テクノリンク" in memo


def test_one_difference_has_one_rate() -> None:
    """同じ差額（最安との 90,000円）が欄によって 4.1% と 4.2% にならない（盲評価で指摘）。"""
    sheet, _ = _setup("REQ-2026-0512")
    texts = [f.text for f in sheet.facts if "90,000円" in f.text]
    assert len(texts) == 2 and all("（4.2%）" in t for t in texts)


def test_a_single_quote_is_never_called_the_cheapest() -> None:
    from app.application.argument import build_argument

    c = WORLD.case("REQ-2026-0537")
    ci = case_input(WORLD, c)
    ev = evaluate(ci, judge_date=c.expected.judge_date)
    memo = "\n".join(build_argument(ev, build_facts(ci, ev), ev.required_reasons))
    assert "最も低い" not in memo and "最も早く" not in memo


def test_an_item_pinned_on_the_wrong_supplier_blocks() -> None:
    """東邦の見積にない送料を「東邦は送料のため高い」と書いたら止める（盲評価で見つかった取り違え）。"""
    sheet, req = _setup("REQ-2026-0521")
    body = template_draft(sheet, req)
    body.non_selection["Q-0521-01"] = (
        "東邦パッケージは最小発注数量による過剰分と送料のため総調達コストが高い[[F14]]。"
    )
    issues = [i for i in check(body, sheet, req, NAMES).issues if i.kind == "attribution"]
    assert [i.span for i in issues] == ["送料"]
    # 比べる文（選定先の送料）や、本当に持っている項目は止めない
    body.non_selection["Q-0521-01"] = (
        "東邦パッケージは送料がないが、選定先は送料を含めても安い[[F14]]。"
    )
    body.selection_reason += "東邦パッケージは最小発注数量のため高い[[F14]]。"
    assert not [i for i in check(body, sheet, req, NAMES).issues if i.kind == "attribution"]


def test_words_of_the_requirements_are_not_items_of_one_supplier() -> None:
    """0518 の必須条件「組立・設置込み」は、組立設置のオプションがない協和について書いてもよい。"""
    sheet, req = _setup("REQ-2026-0518")
    body = template_draft(sheet, req)
    body.selection_reason += "協和オフィス家具は組立設置込みで条件を満たす[[F4]]。"
    assert not [i for i in check(body, sheet, req, NAMES).issues if i.kind == "attribution"]


def test_the_compared_supplier_is_not_the_owner_of_an_item() -> None:
    """「テクノリンクは選定先より安いが、保証延長と送料を加えると高い」の送料はテクノリンクのもの（選定先は比べる相手）。"""
    sheet, req = _setup("REQ-2026-0512")
    body = template_draft(sheet, req)
    body.selection_reason += "テクノリンクは見積書の金額こそ選定先より安いが、必須の保証延長と送料を加えると高い[[F17]]。"
    assert not [i for i in check(body, sheet, req, NAMES).issues if i.kind == "attribution"]


def test_a_wrong_weekday_is_blocked() -> None:
    """日付は事実どおりでも、曜日が違えば止める（事実の一覧の曜日と照らす）。"""
    import re

    sheet, req = _setup("REQ-2026-0512")
    fact = next(f for f in sheet.facts if re.search(r"\d{1,2}/\d{1,2}（[月火水木金土日]）", f.text))
    m = re.search(r"(\d{1,2})/(\d{1,2})（([月火水木金土日])）", fact.text)
    assert m
    wrong = "月火水木金土日"[("月火水木金土日".index(m.group(3)) + 1) % 7]
    body = _good()
    body.selection_reason += f"着荷は {m.group(1)}月{m.group(2)}日（{wrong}）である[[{fact.id}]]。"
    issues = check(body, sheet, req, NAMES).issues
    assert any(i.kind == "date" and "曜日" in i.message for i in issues)
    body = _good()
    body.selection_reason += (
        f"着荷は {m.group(1)}月{m.group(2)}日（{m.group(3)}）である[[{fact.id}]]。"
    )
    assert not any("曜日" in i.message for i in check(body, sheet, req, NAMES).issues)
