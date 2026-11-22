"""仕入先シミュレータが返しうる見積を、前もって読み取って記録する（公開デモを API キーなしで流すため）。

シミュレータは、依頼のあった案件 × 仕入先ごとに原本を作って返す（app.simulator.replies.quote_for）。
その基準日の原本を読み、記録（domain/replays/extract）に残す。すでに記録があるものは呼ばない。
届いた原本は app.ingest.demo_link が同じ基準日の原本に結びつけ、この記録を引く。

  uv run python -m app.eval.record_sim            # 足りない記録だけ作る（GEMINI_API_KEY が要る）
  uv run python -m app.eval.record_sim --check    # 記録が揃っているかだけ確かめる（API は呼ばない）
"""

from __future__ import annotations

import argparse
import asyncio

from app.core.config import get_settings
from app.docgen import render
from app.domain.schema import CaseFile
from app.ingest.extract import extract_quote
from app.ingest.normalize import SupplierRef
from app.llm.providers.replay import ReplayMiss
from app.llm.service import LLMService, MemoryCallStore
from app.seed.background import SPECS, _case_numbers  # pyright: ignore[reportPrivateUsage]
from app.simulator.replies import case_of, quote_for, world

# 見積を依頼できる段階の案件（受付・回収中）。基準案件と背景案件と実測用の型
OPEN = ("received", "collecting")


def _cases() -> list[CaseFile]:
    w = world()
    out = [c for c in w.cases if c.status in OPEN]
    order = sorted(SPECS, key=lambda s: -s.days_ago)
    for s, no in zip(order, _case_numbers(order, {c.case_no for c in w.cases}), strict=True):
        if s.outcome in OPEN and (cf := case_of(no)):
            out.append(cf)
    out += [cf for t in (1, 2, 3) if (cf := case_of(f"REQ-2026-77{t}0"))]
    return out


async def run(check: bool) -> tuple[int, int, int]:
    w = world()
    settings = get_settings()
    llm = LLMService(settings, MemoryCallStore())
    refs = [SupplierRef(s.code, s.name, s.name_en) for s in w.suppliers]
    have = made = missing = 0
    for cf in _cases():
        for s in w.suppliers:
            if s.status != "active" or cf.request.category not in s.categories:
                continue
            q = quote_for(cf, s)
            doc = render(w, cf, q)
            identity = f"doc:{doc.sha256}"
            args = dict(filename=doc.filename, data=doc.content, request=cf.request, suppliers=refs,
                        llm=llm, settings=settings, identity=identity)  # fmt: skip
            try:
                await extract_quote(**args, mode="replay")  # type: ignore[arg-type]
                have += 1
                continue
            except ReplayMiss:
                pass
            if check:
                missing += 1
                print(f"  記録なし：{cf.case_no} {s.code} {q.format}")
                continue
            await extract_quote(**args, mode="live",  # type: ignore[arg-type]
                                record={"case": cf.case_no, "quote": q.id, "source": "simulator"})  # fmt: skip
            made += 1
            print(f"  記録した：{cf.case_no} {s.code} {q.format}")
    return have, made, missing


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args()
    have, made, missing = asyncio.run(run(a.check))
    print(f"記録あり {have}・新しく記録 {made}・記録なし {missing}")
    raise SystemExit(1 if missing else 0)


if __name__ == "__main__":
    main()
