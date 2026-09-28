"""盲評価ページ用のデータを作る（docs/m4b_workspace.md §3.5）。

2 つの評価の回（例：Flash-Lite と Flash）の下書きを場面ごとに組にし、左右をランダムに入れ替える。
どちらがどのモデルかの対応（鍵）はページに入れず、別のファイルに残す。

    uv run python -m app.eval.review_data lite flash --out <ページ用 JSON> --key <鍵の JSON>
"""

from __future__ import annotations

import argparse
import asyncio
import json
import random
from pathlib import Path
from typing import Any

from app.application import service
from app.core.db import get_sessionmaker
from app.eval.drafting import RUNS
from app.ingest.service import load_case


async def _context(case_no: str, quote: str) -> dict[str, Any]:
    async with get_sessionmaker()() as s:
        case = await load_case(s, case_no)
        assert case is not None
        title = case.title
        case.selected_quote_key = quote
        ctx, ev = await service.context_for(s, case)
        await s.rollback()
        return {
            "title": title,
            "supplier": ctx.sheet.suppliers[quote],
            "recommended": ev.chosen == ev.recommendation.quote_id,
            "priority": "納期優先" if ev.recommendation.priority == "delivery" else "コスト優先",
            "required": [f"{r.article}（{r.label}）" for r in ctx.required],
            "facts": [f"{f.id} {f.text}" for f in ctx.sheet.facts],
            "suppliers": ctx.sheet.suppliers,
        }


async def build(a: str, b: str, seed: int) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    runs = {
        name: json.loads((RUNS / f"{name}.json").read_text(encoding="utf-8")) for name in (a, b)
    }
    key = lambda r: (r["case"], r["scenario"], r["quote"], r["instruction"] or "")  # noqa: E731
    by = {
        name: {key(r): r for r in run["runs"] if r["scenario"] != "revise" and not r["error"]}
        for name, run in runs.items()
    }
    rnd = random.Random(seed)
    pairs, answer = [], {}
    for k in sorted(set(by[a]) & set(by[b])):
        case_no, scenario, quote, instruction = k
        left, right = (a, b) if rnd.random() < 0.5 else (b, a)
        pid = f"p{len(pairs) + 1:02d}"
        answer[pid] = {
            "A": runs[left]["label"],
            "B": runs[right]["label"],
            "case": case_no,
            "scenario": scenario,
        }
        pairs.append({
            "id": pid,
            "case": case_no,
            "scenario": {"draft": "推荐的公司", "draft-alt": "选推荐以外的公司", "draft-hint": "起草前给了补充"}[scenario],
            "supplement": instruction,
            **await _context(case_no, quote),
            "A": by[left][k]["body"],
            "B": by[right][k]["body"],
        })  # fmt: skip
    return pairs, answer


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("a")
    ap.add_argument("b")
    ap.add_argument("--out", required=True)
    ap.add_argument("--key", required=True)
    ap.add_argument("--seed", type=int, default=7)
    args = ap.parse_args()
    pairs, answer = asyncio.run(build(args.a, args.b, args.seed))
    Path(args.out).write_text(json.dumps(pairs, ensure_ascii=False), encoding="utf-8")
    Path(args.key).write_text(
        json.dumps(answer, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(f"{len(pairs)} 組")


if __name__ == "__main__":
    main()
