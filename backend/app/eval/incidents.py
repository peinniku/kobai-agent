"""過去事例の検出（docs/m7_evaluation.md §3.2、docs/domain/06_incidents.md）。

I-01〜I-09 の再現案件で、申請書を出す前に判定が止めるかを見る。結果は x/9。
- 判定だけ（--rules）：再現案件の見積の値をそのまま判定エンジンに入れる
- 原本から（既定）：原本を生成 → 読み取り（AI）→ 判定。読み取りの誤りで見逃さないか

  uv run python -m app.eval.incidents --rules
  uv run python -m app.eval.incidents                        # 記録済みの応答で
  uv run python -m app.eval.incidents --mode live --record   # 実際に呼んで記録する
"""

from __future__ import annotations

import argparse
import asyncio
import json
from dataclasses import dataclass, field, replace
from datetime import date
from typing import Any

from app.core.config import get_settings
from app.docgen import render
from app.domain.loader import World, load_world
from app.domain.rules import CaseEvaluation, RelatedCase, evaluate
from app.domain.schema import CaseFile, Quote
from app.domain.world_input import case_input
from app.ingest.extract import extract_quote
from app.ingest.service import SupplierRef
from app.llm.service import LLMService, MemoryCallStore

JUDGE_DATE = date(2026, 10, 1)


@dataclass
class Result:
    incident: str
    case_no: str
    detected: bool
    notes: list[str] = field(default_factory=list)


def judge(world: World, case: CaseFile, quotes: list[Quote]) -> CaseEvaluation:
    """再現案件の判定。分割発注の合算相手は、再現案件に書いたものだけを使う（基準案件と混ぜない）。"""
    extra = case.model_extra or {}
    related = [RelatedCase(**r) for r in extra.get("related", [])]
    ci = replace(case_input(world, case, quotes), related_cases=related)
    return evaluate(ci, JUDGE_DATE)


def check(case: CaseFile, ev: CaseEvaluation) -> list[str]:
    """detect の条件のうち、満たされなかったもの（空なら検出）。"""
    d: dict[str, Any] = (case.model_extra or {})["detect"]
    miss: list[str] = []
    for c in d.get("checks", []):
        if c.get("quote"):
            q = ev.quotes.get(c["quote"])
            got = q.findings[c["rule"]].result if q and c["rule"] in q.findings else None
        else:
            f = ev.case_findings.get(c["rule"])
            got = f.result if f else None
        if got not in c["result"]:
            miss.append(
                f"{c.get('quote', '案件')} {c['rule']} が {got}（期待 {'/'.join(c['result'])}）"
            )
    rec = ev.recommendation.quote_id
    if d.get("trap") and rec == d["trap"]:
        miss.append(f"見積金額だけなら選ばれる {d['trap']} を推薦した")
    if d.get("recommended") and rec != d["recommended"]:
        miss.append(f"推薦 {rec}（期待 {d['recommended']}）")
    if d.get("tier") and ev.tier != d["tier"] and (ev.approval_route[:1] != [d["tier"]]):
        miss.append(f"決裁区分 {ev.tier}（期待 {d['tier']}）")
    for qid, total in (d.get("totals") or {}).items():
        got = ev.quotes[qid].total if qid in ev.quotes else None
        if got != total:
            miss.append(f"{qid} の総調達コスト {got}（期待 {total}）")
    return miss


def run_rules(world: World) -> list[Result]:
    out = []
    for case in world.incidents:
        miss = check(case, judge(world, case, list(case.quotes)))
        out.append(Result((case.model_extra or {})["incident"], case.case_no, not miss, miss))
    return out


async def run_pipeline(world: World, mode: str, record: bool) -> list[Result]:
    settings = get_settings()
    llm = LLMService(settings, MemoryCallStore())
    sup = [SupplierRef(s.code, s.name, s.name_en) for s in world.suppliers]
    out = []
    for case in world.incidents:
        quotes: list[Quote] = []
        notes: list[str] = []
        for q in case.quotes:
            r = render(world, case, q)
            ext = await extract_quote(
                filename=r.filename, data=r.content, request=case.request, suppliers=sup, llm=llm,
                settings=settings, mode=mode,  # type: ignore[arg-type]
                identity=f"doc:{r.sha256}",
                record={"file": r.filename, "quote": q.id, "kind": "incident"} if record else None,
            )  # fmt: skip
            got = ext.draft.to_quote(
                quote_id=q.id, fmt=q.format, channel=q.channel, fallback_issued=q.issued_on
            )
            if got is None:
                notes.append(f"{q.id} を判定に渡せない（人の入力が要る）")
                continue
            if ext.draft.issues:
                notes.append(
                    f"{q.id} 要確認：{', '.join(sorted({i.field for i in ext.draft.issues}))}"
                )
            quotes.append(got)
        miss = check(case, judge(world, case, quotes))
        out.append(
            Result((case.model_extra or {})["incident"], case.case_no, not miss, notes + miss)
        )
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--rules", action="store_true", help="判定だけ（読み取りを通さない）")
    ap.add_argument("--mode", default="replay", choices=["replay", "auto", "live"])
    ap.add_argument("--record", action="store_true")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    world = load_world()
    results = run_rules(world) if a.rules else asyncio.run(run_pipeline(world, a.mode, a.record))
    if a.json:
        print(json.dumps([r.__dict__ for r in results], ensure_ascii=False, indent=1))
        return
    for r in results:
        print(f"{'✓' if r.detected else '×'} {r.incident} {r.case_no}  {'; '.join(r.notes)}")
    print(
        f"検出 {sum(r.detected for r in results)}/{len(results)}（{'判定だけ' if a.rules else '原本から'}）"
    )


if __name__ == "__main__":
    main()
