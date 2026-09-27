"""記録済みの実際の読み取り（domain/replays/）で、基準案件の判定・推薦が正解と一致するか。

指示文・型・前処理・原本を変えると記録の鍵が変わり、ここが ReplayMiss で落ちる。
そのときは記録を取り直す：uv run python -m app.eval.extraction --record
"""

from __future__ import annotations

import pytest

from app.core.config import Settings
from app.docgen import render
from app.domain.loader import DEFAULT_DOMAIN_DIR, load_world
from app.domain.rules import evaluate
from app.domain.schema import CaseFile
from app.domain.world_input import case_input
from app.ingest.extract import extract_quote
from app.ingest.normalize import SupplierRef
from app.llm.service import LLMService, MemoryCallStore

WORLD = load_world()
SUP = [SupplierRef(s.code, s.name, s.name_en) for s in WORLD.suppliers]


def _settings() -> Settings:
    return Settings(domain_dir=DEFAULT_DOMAIN_DIR, llm_provider="replay")


@pytest.mark.parametrize("case", [c for c in WORLD.cases if c.quotes], ids=lambda c: c.case_no)
async def test_recorded_readings_give_the_expected_judgement(case: CaseFile) -> None:
    assert (DEFAULT_DOMAIN_DIR / "replays").is_dir(), "記録がありません"
    settings = _settings()
    llm = LLMService(settings, MemoryCallStore())
    quotes = []
    for q in case.quotes:
        r = render(WORLD, case, q)
        out = await extract_quote(
            filename=r.filename, data=r.content, request=case.request, suppliers=SUP, llm=llm,
            settings=settings, mode="replay", identity=f"doc:{r.sha256}",
        )  # fmt: skip
        assert out.chosen.response.source == "replay"
        got = out.draft.to_quote(
            quote_id=q.id, fmt=q.format, channel=q.channel, fallback_issued=q.issued_on
        )
        assert got is not None, q.id
        quotes.append(got)
    ev = evaluate(case_input(WORLD, case, quotes), judge_date=case.expected.judge_date)
    for qid, exp in case.expected.quotes.items():
        assert ev.quotes[qid].total == exp.total, qid
        assert {r: f.result for r, f in ev.quotes[qid].findings.items()} == exp.findings, qid
    want = case.expected.recommendation.quote if case.expected.recommendation else None
    assert ev.recommendation.quote_id == want


def test_every_original_has_a_recording() -> None:
    files = {p.stem for p in (DEFAULT_DOMAIN_DIR / "replays" / "extract").glob("*.json")}
    assert len(files) >= len(WORLD.fixtures) + sum(len(c.quotes) for c in WORLD.cases)
