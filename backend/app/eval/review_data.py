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
            "A": left,  # 回の名前（例：lite-v8）。モデルは label
            "B": right,
            "labels": {left: runs[left]["label"], right: runs[right]["label"]},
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


PACK_HEAD = (
    "# 購買申請書の下書き（組ごとに 2 版）\n\n"
    "本文中の [[F5]] は、事実の一覧の F5 を根拠にしたという印。【理由を書いてください】は、担当者が判断を書くために"
    "残した記入欄（AI が書けない判断の欄。残っていること自体は正しい動き）。\n\n"
)


def pack(pairs: list[dict[str, Any]], swap: bool) -> str:
    """AI の評価者に渡す材料（Markdown）。swap なら A と B を入れ替える（位置の偏りを見るため）。"""

    def body(p: dict[str, Any], b: dict[str, Any]) -> str:
        out = [f"【選定理由】{b['selection_reason']}"]
        out += [
            f"【非選定理由：{p['suppliers'].get(q, q)}】{t}"
            for q, t in b.get("non_selection", {}).items()
        ]
        out += [f"【規程が求める理由（{c}）】{t}" for c, t in b.get("special_reasons", {}).items()]
        return "\n".join(out)

    parts = []
    for p in pairs:
        a, b = (p["B"], p["A"]) if swap else (p["A"], p["B"])
        parts.append(
            f"## {p['id']}　{p['case']}　{p['title']}\n場面：{p['scenario']}\n"
            f"発注先：{p['supplier']}（{'推薦どおり' if p['recommended'] else '推薦と異なる担当者の選択'}）・{p['priority']}\n"
            f"規程が求める理由：{'、'.join(p['required']) or 'なし'}\n"
            + (f"担当者の補足：{p['supplement']}\n" if p["supplement"] else "")
            + "事実の一覧：\n"
            + "\n".join("  " + f for f in p["facts"])
            + f"\n\n### 版 A\n{body(p, a)}\n\n### 版 B\n{body(p, b)}\n"
        )
    return PACK_HEAD + "\n---\n\n".join(parts)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("a")
    ap.add_argument("b")
    ap.add_argument("--out", required=True)
    ap.add_argument("--key", required=True)
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--pack", help="AI の評価者に渡す材料の出力先（.md）。<名前>-swapped.md も作る")
    args = ap.parse_args()
    pairs, answer = asyncio.run(build(args.a, args.b, args.seed))
    Path(args.out).write_text(json.dumps(pairs, ensure_ascii=False), encoding="utf-8")
    Path(args.key).write_text(
        json.dumps(answer, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    if args.pack:
        Path(args.pack).write_text(pack(pairs, swap=False), encoding="utf-8")
        Path(args.pack.replace(".md", "-swapped.md")).write_text(
            pack(pairs, swap=True), encoding="utf-8"
        )
    print(f"{len(pairs)} 組")


if __name__ == "__main__":
    main()
