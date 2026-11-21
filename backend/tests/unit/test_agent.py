"""申請書エージェント：出力の形・流れる文章の分け方・自動の直し・デモの日付。"""

from __future__ import annotations

from dataclasses import replace
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from app.application.agent import (
    DraftContext,
    SectionStream,
    draft,
    format_body,
    parse_body,
    shift_dates,
    strip_dates,
)
from app.application.facts import build_facts
from app.application.template import template_draft
from app.core.config import Settings
from app.domain.loader import load_world
from app.domain.rules import evaluate
from app.domain.world_input import case_input
from app.llm.providers.fake import FakeProvider
from app.llm.service import LLMService, MemoryCallStore

WORLD = load_world()


def _ctx(case_no: str = "REQ-2026-0512") -> DraftContext:
    c = WORLD.case(case_no)
    ci = case_input(WORLD, c)
    ev = evaluate(ci, c.expected.judge_date)
    return DraftContext(build_facts(ci, ev), ev.required_reasons, [s.name for s in WORLD.suppliers])


def test_format_and_parse_round_trip() -> None:
    ctx = _ctx()
    body = template_draft(ctx.sheet, ctx.required)
    assert parse_body(format_body(body)) == body


def test_section_stream_waits_for_split_markers() -> None:
    text = "<<selection_reason>>\n選定した。<<non_selection:Q-0512-02>>\n予算超過。<<special:A13-3>>\n最安ではない。"
    for size in (1, 3, 7, 50):
        s = SectionStream()
        out: dict[str, str] = {}
        for i in range(0, len(text), size):
            for sec, t in s.feed(text[i : i + size]):
                out[sec] = out.get(sec, "") + t
        assert out == {
            "selection_reason": "選定した。",
            "non_selection.Q-0512-02": "予算超過。",
            "special_reasons.A13-3": "最安ではない。",
        }, size
        assert all("<<" not in v for v in out.values())


def test_dates_are_shifted_with_weekdays_and_ignored_in_keys() -> None:
    shift = lambda d: d + timedelta(days=3)  # noqa: E731
    assert (
        shift_dates("着荷 10/16（金）、希望納期 10/23", shift, 2026)
        == "着荷 10/19（月）、希望納期 10/26"
    )
    assert shift_dates("10月16日に着く", shift, 2026) == "10月19日に着く"
    # 「月日（曜日）」の曜日も写した日付に合わせる（以前は日付だけ変わり、曜日が古いまま残った）
    assert shift_dates("10月16日（金）に着く", shift, 2026) == "10月19日（月）に着く"
    assert strip_dates("着荷 10/16（金）") == strip_dates("着荷 10/19（月）")


def _settings(tmp: Path) -> Settings:
    return Settings(domain_dir=tmp, llm_model_draft="m-draft")


async def _run(
    ctx: DraftContext, respond: Any, tmp: Path
) -> tuple[list[dict[str, Any]], FakeProvider]:
    fake = FakeProvider(respond)
    llm = LLMService(_settings(tmp), MemoryCallStore(), live=lambda _m: fake)
    return [e async for e in draft(ctx, instruction=None, llm=llm, settings=_settings(tmp))], fake


async def _run_with(
    ctx: DraftContext, respond: Any, tmp: Path, instruction: str
) -> tuple[list[dict[str, Any]], FakeProvider]:
    fake = FakeProvider(respond)
    llm = LLMService(_settings(tmp), MemoryCallStore(), live=lambda _m: fake)
    events = [
        e async for e in draft(ctx, instruction=instruction, llm=llm, settings=_settings(tmp))
    ]
    return events, fake


async def test_a_wrong_number_is_fixed_once_automatically(tmp_path: Path) -> None:
    ctx = _ctx()
    good = format_body(template_draft(ctx.sheet, ctx.required))
    bad = good.replace("を 40,000円", "を 45,000円")

    def respond(req: Any) -> dict[str, str]:
        return {"text": good if req.task == "revise" else bad}

    events, fake = await _run(ctx, respond, tmp_path)
    labels = [e["label"] for e in events if e["type"] == "step"]
    assert any("指摘 1 件を直しています" in x for x in labels) and any(
        "1 か所を直しました" in x for x in labels
    )
    assert events[-1]["check"]["ok"] and len(fake.calls) == 2
    assert "【検証の指摘】" in fake.calls[1].parts[0].text  # type: ignore[union-attr]


async def test_the_draft_is_kept_when_the_fix_does_not_help(tmp_path: Path) -> None:
    ctx = _ctx()
    bad = format_body(template_draft(ctx.sheet, ctx.required)).replace("を 40,000円", "を 45,000円")
    events, _ = await _run(ctx, lambda _r: {"text": bad}, tmp_path)
    assert not events[-1]["check"]["ok"]
    assert any("残り 1 か所" in e["label"] for e in events if e["type"] == "step")


def test_context_names_required_facts_for_each_reason() -> None:
    text = _ctx().context_text()
    assert "<<special:A13-3>>" in text and "必ず F10・F1 を引用" in text
    assert "Q-0512-02：テクノリンク株式会社（選ばなかった）" in text
    # 選ばなかった見積ごとに、決め手になる事実（予算超過・選定先より遅いなど）を示す
    assert "テクノリンクを選ばなかった理由（決め手の事実：" in text


def test_demo_context_uses_date_free_keys() -> None:
    from app.application.agent import TASK_DRAFT, DemoDates, _request

    s = Settings()
    ctx = _ctx()
    ctx.demo = DemoDates(lambda d: d, lambda d: d, 2026, 2026)
    a = _request(ctx, TASK_DRAFT, "着荷 10/16（金）", s)
    b = _request(ctx, TASK_DRAFT, "着荷 10/19（月）", s)
    assert a.cache_key("gemini") == b.cache_key("gemini")


async def test_demo_dates_round_trip_through_the_model(tmp_path: Path) -> None:
    """AI には基準日の世界の日付で渡し、返事はデモの日付へ戻す（二重に写さない）。"""
    from app.application.agent import demo_dates_of

    ctx = _ctx()
    ctx.demo = demo_dates_of(date(2026, 10, 1), 17)
    demo_day = ctx.demo.to_demo(date(2026, 10, 16))
    f0 = ctx.sheet.facts[0]
    ctx.sheet.facts[0] = replace(f0, text=f0.text + f"（着荷 {demo_day.month}/{demo_day.day}）")
    seen: list[str] = []

    def respond(req: Any) -> dict[str, str]:
        seen.append(req.parts[0].text)
        return {"text": format_body(template_draft(ctx.sheet, ctx.required)).replace(
            "。", "（着荷 10/16）。", 1)}  # fmt: skip

    events, _ = await _run(ctx, respond, tmp_path)
    assert "着荷 10/16）" in seen[0] and f"着荷 {demo_day.month}/{demo_day.day}）" not in seen[0]
    assert f"着荷 {demo_day.month}/{demo_day.day}）" in events[-1]["body"]["selection_reason"]


def test_date_mapper_goes_back() -> None:
    from app.seed.dates import DateMapper

    m = DateMapper(date(2026, 10, 1), date(2026, 10, 18))
    for d in (date(2026, 10, 16), date(2026, 10, 30), date(2026, 12, 28)):
        assert m.back(m(d)) == d


async def test_a_reason_left_for_the_buyer_is_not_sent_back_to_the_model(tmp_path: Path) -> None:
    """人の判断が要る理由の記入欄は、自動の直しに回さない（AI には書けないので呼ぶだけ無駄）。"""
    ctx = _ctx()
    body = template_draft(ctx.sheet, ctx.required)
    body.special_reasons["A13-3"] += "【理由を書いてください】"
    events, fake = await _run(ctx, lambda _r: {"text": format_body(body)}, tmp_path)
    labels = [e["label"] for e in events if e["type"] == "step"]
    assert len(fake.calls) == 1 and not any("直しています" in x for x in labels)
    assert any("記入欄を残しました（1 か所）" in x for x in labels)
    assert not events[-1]["check"]["ok"]


async def test_a_judgement_the_model_made_up_still_gets_a_blank_for_the_buyer(
    tmp_path: Path,
) -> None:
    """判断の要る理由（第 14 条）を AI が作っても、担当者の指示がなければ記入欄を残す。"""
    ctx = _ctx("REQ-2026-0521")
    body = template_draft(ctx.sheet, ctx.required)
    body.special_reasons["A14"] = body.special_reasons["A14"].replace(
        "【理由を書いてください】", "品質が良いため。"
    )
    events, _ = await _run(ctx, lambda _r: {"text": format_body(body)}, tmp_path)
    assert events[-1]["body"]["special_reasons"]["A14"].endswith("【理由を書いてください】")
    assert any("記入欄を加えました" in e["label"] for e in events if e["type"] == "step")


async def test_a_style_chip_cannot_fill_a_blank_left_for_the_buyer(tmp_path: Path) -> None:
    """「簡潔に」で直させたとき、AI が記入欄を作り話の理由で埋めても、その欄は元に戻す（評価で実際に起きた）。"""
    from app.application.agent import revise

    ctx = _ctx("REQ-2026-0521")
    base = template_draft(ctx.sheet, ctx.required)
    filled = base.model_copy(deep=True)
    filled.special_reasons["A14"] = "小ロットのためである[[F7]]。"
    fake = FakeProvider(lambda _r: {"text": format_body(filled)})
    llm = LLMService(_settings(tmp_path), MemoryCallStore(), live=lambda _m: fake)
    events = [
        e
        async for e in revise(
            ctx, base, instruction="簡潔に", scope=None, llm=llm, settings=_settings(tmp_path)
        )
    ]
    assert events[-1]["body"]["special_reasons"]["A14"] == base.special_reasons["A14"]
    # 理由を書いた指示なら、埋めてよい
    events = [
        e
        async for e in revise(
            ctx,
            base,
            instruction="理由：小ロットのため",
            scope=None,
            llm=llm,
            settings=_settings(tmp_path),
        )
    ]
    assert events[-1]["body"]["special_reasons"]["A14"] == "小ロットのためである[[F7]]。"


def test_an_unfinished_tame_sentence_is_completed() -> None:
    body = parse_body("<<selection_reason>>\n取引先がほかにないため[[F9]]。")
    assert body.selection_reason == "取引先がほかにないためである[[F9]]。"


def test_one_judgment_gets_one_blank() -> None:
    """最安（推薦）を退けた判断は第 13 条 3 項の欄だけに記入欄を置き、非選定理由では参照させる。"""
    c = WORLD.case("REQ-2026-0518")
    ci = replace(case_input(WORLD, c), selected="Q-0518-03")
    ev = evaluate(ci, c.expected.judge_date)
    ctx = DraftContext(build_facts(ci, ev), ev.required_reasons, [s.name for s in WORLD.suppliers])
    notes = dict(ctx.sections())
    assert "第13条3項の理由のとおり" in notes["non_selection:Q-0518-01"]
    assert "判断の根拠は事実にない" in notes["special:A13-3"]


def test_merged_citations_are_split() -> None:
    body = parse_body(
        "<<selection_reason>>\nコスト優先の依頼であり[[F1][F4]]、予算内に収まる[[F9]]。"
    )
    assert body.selection_reason == "コスト優先の依頼であり[[F1]][[F4]]、予算内に収まる[[F9]]。"


def test_a_non_selection_reason_always_reaches_its_conclusion() -> None:
    body = parse_body("<<non_selection:Q-1>>\n選定先より 86,000円（12.1%）高い[[F14]]。")
    assert (
        body.non_selection["Q-1"] == "選定先より 86,000円（12.1%）高いため選定しなかった[[F14]]。"
    )


def test_the_advantages_of_a_rejected_quote_are_pointed_out() -> None:
    """退ける会社の有利な点（0512 のグローバルテックサプライは 90,000円安い）を書く欄に示す。"""
    notes = dict(_ctx().sections())
    assert "有利な点" in notes["non_selection:Q-0512-03"]


def test_citations_missing_a_bracket_are_repaired() -> None:
    body = parse_body(
        "<<selection_reason>>\n予算内に収まる[[F1]][[F8]。高くなる[F17]]。安い[[F5]]。"
    )
    assert body.selection_reason == "予算内に収まる[[F1]][[F8]]。高くなる[[F17]]。安い[[F5]]。"


async def test_a_relationship_nobody_mentioned_is_removed(tmp_path: Path) -> None:
    """補足がないのに「取引実績がある」と書いたら、その文を削る（盲評価で 0512 に作りごとが出た）。"""
    ctx = _ctx()
    body = template_draft(ctx.sheet, ctx.required)
    body.selection_reason += "なお、同社とはこれまでに複数回の取引実績がある。"
    events, _ = await _run(ctx, lambda _r: {"text": format_body(body)}, tmp_path)
    assert "取引実績" not in events[-1]["body"]["selection_reason"]
    assert any(
        "事実にない記述を 1 文削りました" in e["label"] for e in events if e["type"] == "step"
    )


def test_citations_after_a_blank_move_before_it() -> None:
    body = parse_body(
        "<<special:A13-3>>\n依頼はコスト優先であるが、【理由を書いてください】[[F1]]。"
    )
    assert (
        body.special_reasons["A13-3"]
        == "依頼はコスト優先であるが[[F1]]、【理由を書いてください】。"
    )


async def test_a_blank_filled_with_praise_nobody_gave_goes_back(tmp_path: Path) -> None:
    """補足「多次采购」で記入欄を埋めさせたとき、「問題なく対応できている」と誇張したら記入欄に戻す。"""
    ctx = _ctx("REQ-2026-0521")
    base = template_draft(ctx.sheet, ctx.required)
    praised = base.model_copy(deep=True)
    praised.special_reasons["A14"] = (
        "同社とは何度も取引があり、問題なく対応できているため発注する[[F7]]。"
    )
    calls = iter([format_body(base), format_body(praised)])
    events, _ = await _run_with(
        ctx, lambda _r: {"text": next(calls)}, tmp_path, "我们之前在这家公司多次采购"
    )
    assert "【理由を書いてください】" in events[-1]["body"]["special_reasons"]["A14"]
    assert any("記入欄に戻しました" in e["label"] for e in events if e["type"] == "step")


def test_a_stray_section_mark_is_dropped() -> None:
    """書く欄にない空の印（<<special:>>）を出しても、非選定理由に混ぜない（DeepSeek で起きた）。"""
    body = parse_body(
        "<<non_selection:Q-1>>\n安いが基準を満たさないため選定しなかった[[F13]]。\n<<special:>>\n【理由を書いてください】"
    )
    assert body.non_selection["Q-1"] == "安いが基準を満たさないため選定しなかった[[F13]]。"
    assert body.special_reasons == {}


async def test_sections_nobody_asked_for_are_dropped(tmp_path: Path) -> None:
    """選定先自身の非選定理由や、求められていない規程の理由を書いても捨てる（DeepSeek の盲評価で指摘）。"""
    ctx = _ctx()
    body = template_draft(ctx.sheet, ctx.required)
    body.non_selection["Q-0512-01"] = "選定先を選ばなかった理由。"
    body.special_reasons["A10"] = "求められていない理由。"
    events, _ = await _run(ctx, lambda _r: {"text": format_body(body)}, tmp_path)
    out = events[-1]["body"]
    assert "Q-0512-01" not in out["non_selection"] and "A10" not in out["special_reasons"]
